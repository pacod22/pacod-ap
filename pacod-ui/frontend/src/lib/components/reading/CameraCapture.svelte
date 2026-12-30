<script lang="ts">
	/**
	 * The viewfinder.
	 *
	 * Live camera with an alignment overlay when the browser will give us one,
	 * and drag-and-drop / file-picker when it will not. The fallback is not a
	 * degraded mode to apologise for — on a laptop it is the normal path, because
	 * the photo was taken on a phone. A slot can say so (`capture.upload: 'first'`):
	 * a file is then offered before the camera (dropped, chosen or pasted), beside
	 * the places things should lie at; on a phone the two are equal buttons.
	 *
	 * Every file is opened here first (upload.ts), so one that cannot be used is
	 * turned down at once, with the reason.
	 *
	 * The overlay is the guidance, chosen by the slot (`capture.guide` in the
	 * agent's reading spec): a dashed ring the subject is meant to fill, with dots
	 * marking which shots are already done ('circle'); an open-hand outline
	 * ('hand'); the numbered places of the kind's `layout` ('layout'); or plain
	 * framing ('none'). It is drawn over the video, never
	 * composited into the capture — on a phone, what is stored is exactly what
	 * the sensor saw.
	 *
	 * On a PC webcam (front-facing, fine pointer) the preview is mirrored like a
	 * selfie, digitally zoomed, and blurred outside the guide so the subject
	 * stands out. The capture is the zoomed view, un-mirrored and un-blurred: the
	 * server's sharpness check scores the whole image, and a mirrored left hand
	 * would read as a right one.
	 */
	import { onDestroy, untrack } from 'svelte';
	import { page } from '$app/state';
	import { m } from '#lib/paraglide/messages.js';
	import { useReadingApp } from '#lib/features/readings/context.ts';
	import type { LayoutSpec } from '#lib/features/readings/index.ts';
	import {
		ACCEPT,
		imagesFrom,
		prepareUpload,
		UploadError,
		type UploadProblem
	} from '#lib/features/readings/upload.ts';

	interface Props {
		/** The alignment overlay (the slot's `capture.guide`). */
		guide: 'circle' | 'hand' | 'layout' | 'none';
		/** The places the 'layout' guide draws (the kind's `layout`). */
		layout?: LayoutSpec | null;
		/** 'first': a file is offered before the camera (the slot's `capture.upload`). */
		upload?: 'fallback' | 'first';
		/** 'skin': with the hand guide, the photo takes itself once a hand fits it. */
		auto?: 'none' | 'skin';
		/** 0-based index of the shot being taken. */
		step: number;
		total: number;
		/** One line of instruction for this shot. */
		instruction: string;
		/** Sub-line: what to line up. */
		detail?: string;
		onCapture: (blob: Blob) => void;
	}

	let {
		guide,
		layout = null,
		upload = 'fallback',
		auto = 'none',
		step,
		total,
		instruction,
		detail = '',
		onCapture
	}: Props = $props();

	const app = useReadingApp();
	let handGuide = $derived(guide === 'hand');
	/** Skin auto-capture samples against the hand outline, so it needs that guide. */
	let autoSkin = $derived(auto === 'skin' && guide === 'hand');

	let video = $state<HTMLVideoElement | null>(null);
	let stream = $state<MediaStream | null>(null);
	let cameraState = $state<'idle' | 'starting' | 'live' | 'unavailable'>('idle');
	let dragging = $state(false);
	let busy = $state(false);
	/** Front-facing camera on a desktop — gets the mirrored, zoomed, blurred preview. */
	let pcCamera = $state(false);
	// A layout needs the whole view; a cup or a hand is held up to the lens.
	let zoom = $state(untrack(() => (guide === 'layout' ? 1 : 1.5)));
	let frame = $state<HTMLDivElement | null>(null);
	let backdrop = $state<HTMLVideoElement | null>(null);
	/** The preview is shown as a selfie — the hand guide must flip with it. */
	let mirrored = $derived(pcCamera && cameraState === 'live');
	/** A phone or a tablet: its own camera and its own photos are equally near. */
	const touch = matchMedia('(pointer: coarse)').matches;
	/** The panel that offers a file first; the viewfinder once the camera is on. */
	let desk = $derived(upload === 'first' && cameraState !== 'live');
	let places = $derived(guide === 'layout' ? (layout?.positions ?? []) : []);

	// Attach the stream from an effect rather than inline in `startCamera`: the
	// element and the stream arrive in either order (`bind:this` lands a tick
	// after the state flip), and assigning at the wrong moment silently leaves a
	// live camera pointed at nothing.
	$effect(() => {
		if (!video || !stream) return;
		video.srcObject = stream;
		// `muted` set as an attribute is ignored by the autoplay policy; it has to
		// be the property, or play() rejects and the frame stays blank.
		video.muted = true;
		video.play().catch(() => {});
	});
	$effect(() => {
		if (!backdrop || !stream) return;
		backdrop.srcObject = stream;
		backdrop.muted = true;
		backdrop.play().catch(() => {});
	});

	async function startCamera() {
		cameraState = 'starting';
		try {
			const media = await navigator.mediaDevices.getUserMedia({
				// `environment` is the rear camera on a phone and is ignored on a
				// laptop; a device with only a front camera still resolves.
				video: {
					facingMode: { ideal: 'environment' },
					width: { ideal: 1920 },
					height: { ideal: 1080 }
				},
				audio: false
			});
			// Stopped or torn down while the permission prompt was open — hand the
			// tracks back instead of leaking a camera nobody can turn off.
			if (cameraState !== 'starting') {
				media.getTracks().forEach((t) => t.stop());
				return;
			}
			const facing = media.getVideoTracks()[0]?.getSettings().facingMode;
			pcCamera = facing !== 'environment' && matchMedia('(pointer: fine)').matches;
			stream = media;
			cameraState = 'live';
		} catch {
			// Denied, absent, or blocked by policy — all the same to the user:
			// there is another way in.
			cameraState = 'unavailable';
		}
	}

	function stopCamera() {
		stream?.getTracks().forEach((t) => t.stop());
		stream = null;
		if (cameraState === 'live' || cameraState === 'starting') cameraState = 'idle';
	}

	onDestroy(stopCamera);

	async function shoot() {
		if (!video || busy) return;
		busy = true;
		try {
			const { sx, sy, sw, sh } = sourceRect(video);
			const canvas = document.createElement('canvas');
			canvas.width = sw;
			canvas.height = sh;
			canvas.getContext('2d')?.drawImage(video, sx, sy, sw, sh, 0, 0, sw, sh);
			const blob = await new Promise<Blob | null>((resolve) =>
				canvas.toBlob(resolve, 'image/jpeg', 0.92)
			);
			if (blob) onCapture(blob);
		} finally {
			busy = false;
		}
	}

	/**
	 * The part of the sensor frame to keep. A phone keeps the whole frame, as
	 * before. A PC camera keeps exactly what the preview shows.
	 */
	function sourceRect(v: HTMLVideoElement) {
		if (!pcCamera) return { sx: 0, sy: 0, sw: v.videoWidth, sh: v.videoHeight };
		return visibleRect(v, zoom);
	}

	/**
	 * The part of the sensor frame the preview shows: the `object-fit: cover`
	 * crop of the frame, narrowed by the zoom, around the centre (mirroring does
	 * not move a centred rectangle).
	 */
	function visibleRect(v: HTMLVideoElement, z: number) {
		const vw = v.videoWidth;
		const vh = v.videoHeight;
		if (!frame) return { sx: 0, sy: 0, sw: vw, sh: vh };
		const fw = frame.clientWidth;
		const fh = frame.clientHeight;
		const cover = Math.max(fw / vw, fh / vh);
		const sw = Math.round(fw / cover / z);
		const sh = Math.round(fh / cover / z);
		return { sx: Math.round((vw - sw) / 2), sy: Math.round((vh - sh) / 2), sw, sh };
	}

	// ---- Auto-capture (hand guide, `auto: 'skin'`) ---------------------------
	// A few times a second the visible frame is shrunk to a tiny sample and
	// compared with the hand outline where it is drawn on screen. Held still
	// for AUTO_HOLD_MS while it fits, the shutter fires by itself. A colour
	// heuristic, no model to download — so it is deliberately forgiving: a
	// missed auto-shot makes the feature useless, a slightly-off one costs a
	// Retake. The shutter always stays. `?camdebug` shows every gate live.
	//
	// "Skin" is judged relative to the centre of the hand itself, not a fixed
	// colour box, so white balance and skin tone do not decide it. What blocks a
	// shot:
	//  * the centre of the hand is not skin-like (nothing there),
	//  * too little of the outline is covered (hand too small / off to a side),
	//  * the band just around the outline is mostly the same colour — a wall,
	//    a face filling the frame, or a hand far too big,
	//  * clearly the other hand: something skin-like in the gap above the thumb
	//    or beside the little finger (where its thumb lands) while the rest of
	//    the surroundings are not skin — with a face behind the hand this check
	//    stays out of the way rather than blocking,
	//  * movement.
	const HAND_PATH =
		'M70 256 C62 226 54 196 52 164 L46 108 Q45 90 58 90 Q70 90 71 106 L73 126 Q75 134 77 126 ' +
		'L77 68 Q77 52 89 52 Q101 52 100 68 L101 124 Q103 132 105 124 ' +
		'L104 54 Q104 38 116 38 Q128 38 128 54 L127 126 Q129 134 131 126 ' +
		'L134 76 Q136 60 148 62 Q160 64 158 80 L151 150 ' +
		'C156 160 164 152 172 140 Q182 126 191 134 Q199 143 191 158 ' +
		'C180 180 170 206 152 228 C146 238 142 248 140 256';
	/** The middle of the hand, in the same viewBox space. */
	const HAND_CORE = { x: 66, y: 150, w: 76, h: 80 };
	/** The gap above the thumb, between thumb and index finger (outside the
	 *  outline) — where the other hand, laid on this outline, puts its fingers. */
	const THUMB_GAP = { x: 162, y: 62, w: 38, h: 62 };
	/** Beside the little finger, outside the outline: where the other hand's
	 *  thumb sticks out when someone lines that hand up the wrong way round. */
	const OTHER_THUMB = { x: 4, y: 140, w: 44, h: 75 };
	/** The outline's own bounds — the viewBox is cropped to them so the drawn
	 *  hand, not empty margin, is what fills the frame. */
	const VB = { x: 44, y: 36, w: 158, h: 222 };
	const SAMPLE_W = 48;
	const TICK_MS = 150;
	const AUTO_HOLD_MS = 1000;
	const GATES = {
		core: 0.7, // centre of the hand skin-like, at least
		cover: 0.5, // share of the outline covered, at least
		// Share of the surrounding band skin-like, at most. High on purpose: on
		// a webcam the user's own face is behind the hand (measured ~0.65); a
		// wall or a face alone filling the outline reads 0.8–1.0.
		band: 0.75,
		motion: 10 // mean luma change per sample between ticks, at most
	};

	let handSvg = $state<SVGSVGElement | null>(null);
	/** 0 → 1 while a fitting, still hand is being held. */
	let holdProgress = $state(0);
	let handFits = $state(false);
	// The hand guide alternates hands from one shot to the next, left first (a
	// kind photographs both hands in turn); the mirrored preview reverses it.
	let flipped = $derived((step % 2 === 0) !== mirrored);
	let debugOn = $derived(page.url.searchParams.has('camdebug'));
	let debug = $state('');

	let sampler: CanvasRenderingContext2D | null = null;
	let mask: CanvasRenderingContext2D | null = null;
	let prevLuma: Float32Array | null = null;
	let holdSince: number | null = null;
	// After a shot the next one waits until the hand has left the outline, so
	// the hand still in view cannot fire the next shot straight away.
	let armed = true;

	$effect(() => {
		if (!autoSkin || cameraState !== 'live') return;
		const id = setInterval(detect, TICK_MS);
		return () => {
			clearInterval(id);
			holdSince = null;
			prevLuma = null;
			holdProgress = 0;
			handFits = false;
		};
	});

	function detect() {
		if (!video || !frame || !handSvg || busy || video.readyState < 2) return;
		const fr = frame.getBoundingClientRect();
		const gr = handSvg.getBoundingClientRect();
		if (!fr.width || !gr.width) return;
		const W = SAMPLE_W;
		const H = Math.max(1, Math.round((W * fr.height) / fr.width));
		const k = W / fr.width;

		sampler ??= document.createElement('canvas').getContext('2d', { willReadFrequently: true });
		mask ??= document.createElement('canvas').getContext('2d', { willReadFrequently: true });
		if (!sampler || !mask) return;
		for (const ctx of [sampler, mask]) {
			if (ctx.canvas.width !== W || ctx.canvas.height !== H) {
				ctx.canvas.width = W;
				ctx.canvas.height = H;
				prevLuma = null;
			}
		}

		// The frame exactly as the user sees it (zoom and mirror included).
		const { sx, sy, sw, sh } = visibleRect(video, pcCamera ? zoom : 1);
		sampler.setTransform(mirrored ? -1 : 1, 0, 0, 1, mirrored ? W : 0, 0);
		sampler.drawImage(video, sx, sy, sw, sh, 0, 0, W, H);
		const px = sampler.getImageData(0, 0, W, H).data;

		// The outline where it is drawn. Channels: red = hand, +green = the
		// centre of the hand. Outside the hand: blue = gap above the thumb, cyan = the other
		// hand's thumb spot, green = the band around the outline (its box, minus
		// the wrist rows).
		const sx2 = (gr.width / VB.w) * k;
		const sy2 = (gr.height / VB.h) * k;
		mask.setTransform(1, 0, 0, 1, 0, 0);
		mask.clearRect(0, 0, W, H);
		mask.setTransform(
			flipped ? -sx2 : sx2,
			0,
			0,
			sy2,
			(gr.left - fr.left) * k + (flipped ? (VB.x + VB.w) * sx2 : -VB.x * sx2),
			(gr.top - fr.top) * k - VB.y * sy2
		);
		mask.globalCompositeOperation = 'source-over';
		mask.fillStyle = '#f00';
		mask.fill(new Path2D(HAND_PATH));
		mask.globalCompositeOperation = 'source-atop';
		mask.fillStyle = '#ff0';
		mask.fillRect(HAND_CORE.x, HAND_CORE.y, HAND_CORE.w, HAND_CORE.h);
		mask.globalCompositeOperation = 'destination-over';
		mask.fillStyle = '#00f';
		mask.fillRect(THUMB_GAP.x, THUMB_GAP.y, THUMB_GAP.w, THUMB_GAP.h);
		mask.fillStyle = '#0ff';
		mask.fillRect(OTHER_THUMB.x, OTHER_THUMB.y, OTHER_THUMB.w, OTHER_THUMB.h);
		mask.fillStyle = '#0f0';
		mask.fillRect(VB.x, VB.y, VB.w, VB.h * 0.85);
		const maskPx = mask.getImageData(0, 0, W, H).data;

		// Chroma per sample, and the hand centre's own colour as the reference.
		const n = W * H;
		const cb = new Float32Array(n);
		const cr = new Float32Array(n);
		const luma = new Float32Array(n);
		let refCb = 0,
			refCr = 0,
			refN = 0,
			core = 0;
		for (let i = 0, p = 0; i < n; i++, p += 4) {
			const r = px[p],
				g = px[p + 1],
				b = px[p + 2];
			luma[i] = 0.299 * r + 0.587 * g + 0.114 * b;
			cb[i] = 128 - 0.168736 * r - 0.331264 * g + 0.5 * b;
			cr[i] = 128 + 0.5 * r - 0.418688 * g - 0.081312 * b;
			if (maskPx[p] > 127 && maskPx[p + 1] > 127) {
				core++;
				// A generous skin box, only to pick the reference samples.
				if (luma[i] > 35 && cb[i] >= 70 && cb[i] <= 135 && cr[i] >= 128 && cr[i] <= 185) {
					refCb += cb[i];
					refCr += cr[i];
					refN++;
				}
			}
		}
		const coreShare = core ? refN / core : 0;
		refCb /= refN || 1;
		refCr /= refN || 1;
		const like = (i: number) =>
			luma[i] > 35 && Math.abs(cb[i] - refCb) <= 14 && Math.abs(cr[i] - refCr) <= 14;

		let hand = 0,
			handLike = 0,
			band = 0,
			bandLike = 0,
			gap = 0,
			gapLike = 0,
			other = 0,
			otherLike = 0,
			motion = 0;
		for (let i = 0, p = 0; i < n; i++, p += 4) {
			if (prevLuma) motion += Math.abs(luma[i] - prevLuma[i]);
			const skin = refN > 0 && like(i);
			if (maskPx[p] > 127) {
				hand++;
				if (skin) handLike++;
			} else {
				const g = maskPx[p + 1] > 127;
				const b = maskPx[p + 2] > 127;
				if (g && b) {
					other++;
					if (skin) otherLike++;
				} else if (b) {
					gap++;
					if (skin) gapLike++;
				}
				if (g && !b) {
					band++;
					if (skin) bandLike++;
				}
			}
		}
		const motionMean = prevLuma ? motion / n : Infinity;
		prevLuma = luma;

		const cover = hand ? handLike / hand : 0;
		const bandShare = band ? bandLike / band : 0;
		const gapShare = gap ? gapLike / gap : 0;
		const otherShare = other ? otherLike / other : 0;
		const pass = {
			core: coreShare >= GATES.core,
			cover: cover >= GATES.cover,
			band: bandShare <= GATES.band,
			hand: !((gapShare > 0.6 || otherShare > 0.25) && bandShare < 0.4),
			still: motionMean <= GATES.motion
		};
		const fits = pass.core && pass.cover && pass.band && pass.hand;
		handFits = fits;
		if (!fits) armed = true;

		if (debugOn) {
			const f = (v: number) => v.toFixed(2);
			const mark = (ok: boolean) => (ok ? '✓' : '✗');
			debug = [
				`core   ${f(coreShare)} ≥${GATES.core} ${mark(pass.core)}`,
				`cover  ${f(cover)} ≥${GATES.cover} ${mark(pass.cover)}`,
				`band   ${f(bandShare)} ≤${GATES.band} ${mark(pass.band)}`,
				`gap ${f(gapShare)} · thumb-left ${f(otherShare)} other hand? ${mark(pass.hand)}`,
				`motion ${f(motionMean)} ≤${GATES.motion} ${mark(pass.still)}`,
				`armed ${armed} · pc ${pcCamera} · mirrored ${mirrored} · flipped ${flipped}`
			].join('\n');
			console.debug('[camdebug]', debug.replaceAll('\n', ' | '));
		}

		const now = performance.now();
		if (fits && pass.still && armed) {
			holdSince ??= now;
			holdProgress = Math.min(1, (now - holdSince) / AUTO_HOLD_MS);
			if (holdProgress >= 1) {
				holdSince = null;
				holdProgress = 0;
				armed = false;
				shoot();
			}
		} else {
			holdSince = null;
			holdProgress = 0;
		}
	}

	// ---- Files ---------------------------------------------------------------
	let fileInput = $state<HTMLInputElement | null>(null);
	let opening = $state(false);
	let problem = $state<UploadProblem | null>(null);
	const PROBLEMS: Record<UploadProblem, () => string> = {
		not_image: m.reading_upload_not_image,
		unsupported: m.reading_upload_unsupported,
		too_small: m.reading_upload_too_small
	};

	async function takeFile(file: File | undefined) {
		if (!file || opening) return;
		problem = null;
		opening = true;
		try {
			onCapture(await prepareUpload(file));
		} catch (e) {
			problem = e instanceof UploadError ? e.problem : 'unsupported';
		} finally {
			opening = false;
		}
	}

	function onPick(e: Event) {
		const input = e.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		// Emptied, or choosing the same file again would change nothing.
		input.value = '';
		void takeFile(file);
	}

	function onDrop(e: DragEvent) {
		e.preventDefault();
		dragging = false;
		// The first picture; without one, the first file, which is then named as no picture.
		void takeFile(imagesFrom(e.dataTransfer)[0] ?? e.dataTransfer?.files[0]);
	}

	// Where files come first, one let go beside the box counts too: the browser would
	// otherwise leave the page to show it. The box's own handlers have run by now.
	const strayFile = (e: DragEvent) =>
		desk && !e.defaultPrevented && !!e.dataTransfer?.types.includes('Files');
	function onDragAnywhere(e: DragEvent) {
		if (!strayFile(e)) return;
		e.preventDefault();
		dragging = true;
	}
	function onDropAnywhere(e: DragEvent) {
		if (strayFile(e)) onDrop(e);
	}

	function onPaste(e: ClipboardEvent) {
		if (!desk) return;
		const [file] = imagesFrom(e.clipboardData);
		if (!file) return;
		e.preventDefault();
		void takeFile(file);
	}
</script>

<svelte:window
	onpaste={onPaste}
	ondragover={onDragAnywhere}
	ondragleave={(e) => e.relatedTarget === null && (dragging = false)}
	ondrop={onDropAnywhere}
/>

{#snippet layoutPlaces(flip: boolean)}
	<!-- Numbered in the order things are laid down. Flipped with a mirrored preview: the
	     places move, their numbers stay readable. -->
	{#each places as p, i (p.id)}
		<span
			class="place"
			style="left:{(flip ? 1 - p.x - p.w : p.x) * 100}%; top:{p.y * 100}%; width:{p.w *
				100}%; height:{p.h * 100}%"
		>
			<span class="place-n">{i + 1}</span>
			{#if app.l(p.label)}<span class="place-label">{app.l(p.label)}</span>{/if}
		</span>
	{/each}
{/snippet}

{#snippet fileField()}
	<!-- No `capture` where files come first: it would open the camera and never the
	     photos a phone already has. -->
	<input
		bind:this={fileInput}
		type="file"
		accept={touch ? 'image/*' : ACCEPT}
		capture={upload === 'first' ? undefined : 'environment'}
		hidden
		onchange={onPick}
	/>
{/snippet}

{#snippet dropzone(sub: string)}
	<div
		class="dropzone"
		class:dragging
		role="button"
		tabindex="0"
		ondragover={(e) => {
			e.preventDefault();
			dragging = true;
		}}
		ondragleave={() => (dragging = false)}
		ondrop={onDrop}
		onclick={() => fileInput?.click()}
		onkeydown={(e) => {
			if (e.key !== 'Enter' && e.key !== ' ') return;
			e.preventDefault();
			fileInput?.click();
		}}
	>
		<span class="r-hand drop-line">{m.reading_capture_drop()}</span>
		<span class="drop-sub">{sub}</span>
	</div>
{/snippet}

{#snippet uploadState()}
	{#if opening}
		<p class="file-note" role="status">{m.reading_upload_opening()}</p>
	{:else if problem}
		<p class="file-note problem" role="alert">{PROBLEMS[problem]()}</p>
	{/if}
{/snippet}

<div class="frame r-dark" class:desk class:laid={guide === 'layout'} bind:this={frame}>
	{#if debugOn && autoSkin && cameraState === 'live'}
		<pre class="camdebug">{debug}</pre>
	{/if}
	<!-- PC camera only: the same feed, blurred, behind the sharp focus area. -->
	{#if pcCamera && cameraState === 'live'}
		<video
			bind:this={backdrop}
			class="feed on backdrop mirror"
			style="--zoom: {zoom}"
			playsinline
			muted
			aria-hidden="true"
		></video>
	{/if}
	<!-- Always mounted, hidden until live: `bind:this` has to be populated before
	     the stream resolves, or there is nothing to attach it to. The wrapper
	     carries the focus mask so the video's zoom transform does not scale it. -->
	<div
		class="focus"
		class:pc={pcCamera && cameraState === 'live'}
		class:hand-guide={handGuide}
		class:no-guide={guide === 'none'}
		class:layout-guide={guide === 'layout'}
	>
		<video
			bind:this={video}
			class="feed"
			class:on={cameraState === 'live'}
			class:mirror={pcCamera}
			style="--zoom: {pcCamera ? zoom : 1}"
			playsinline
			muted
		></video>
	</div>

	<!-- Alignment overlay. Pointer-events off so the shutter underneath stays hit-able. -->
	<div class="overlay" class:on-video={cameraState === 'live'}>
		{#if guide === 'hand'}
			<!-- An open hand facing the lens, with three of its creases. Drawn with
			     the thumb on the right. A left hand photographed straight (phone, or
			     over an upload) shows its thumb on the left, so it is flipped; the
			     mirrored PC preview reverses that, and the right hand is the opposite
			     of the left. -->
			<div class="hand" class:fits={handFits && cameraState === 'live'}>
				<svg
					bind:this={handSvg}
					viewBox="{VB.x} {VB.y} {VB.w} {VB.h}"
					class:flip={flipped}
					aria-hidden="true"
				>
					<path class="hand-edge" d={HAND_PATH} />
					<path class="hand-line" d="M56 168 C80 160 106 154 130 142" />
					<path class="hand-line" d="M148 166 C120 176 92 186 64 200" />
					<path class="hand-line" d="M150 164 C120 188 116 220 130 248" />
				</svg>
				<div class="hand-label" aria-live="polite">
					{#if holdProgress > 0}
						<span class="r-hand">{app.t('capture_auto_hold', m.reading_capture_auto_hold())}</span>
						<span class="hold-bar"><span style="width: {holdProgress * 100}%"></span></span>
					{:else}
						<span class="r-hand">{app.t('capture_fill_hand', m.reading_capture_fill_hand())}</span>
						{#if autoSkin && cameraState === 'live'}
							<span class="auto-hint"
								>{app.t('capture_auto_hint', m.reading_capture_auto_hint())}</span
							>
						{/if}
					{/if}
				</div>
			</div>
		{:else if guide === 'circle'}
			<div class="guide-ring">
				{#each Array(total) as _, i (i)}
					<span
						class="mark"
						class:done={i < step}
						class:now={i === step}
						style="--angle: {(360 / total) * i}deg"
						aria-hidden="true"
					></span>
				{/each}
				<div class="ring-inner">
					<span class="glyph" aria-hidden="true">↻</span>
					<span class="r-hand">{app.t('capture_fill_ring', m.reading_capture_fill_ring())}</span>
				</div>
			</div>
		{:else if places.length && !desk}
			<div class="places" style="--aspect:{layout!.aspect}">{@render layoutPlaces(mirrored)}</div>
		{/if}
	</div>

	<div class="chrome top">
		{#if total > 1}
			<span class="counter">{m.reading_capture_counter({ step: step + 1, total })}</span>
		{/if}
		{#if guide !== 'circle' && total > 1}
			<!-- The ring carries these dots itself; every other guide shows them here. -->
			<span class="hand-marks">
				{#each Array(total) as _, i (i)}
					<span class="mark" class:done={i < step} class:now={i === step} aria-hidden="true"></span>
				{/each}
			</span>
		{/if}
		<p class="instruction r-display">{instruction}</p>
		{#if detail}<p class="detail">{detail}</p>{/if}
	</div>

	{#if desk}
		<div class="desk-body" class:touch>
			{#if places.length}
				<div class="places reference" style="--aspect:{layout!.aspect}" aria-hidden="true">
					{@render layoutPlaces(false)}
				</div>
			{/if}
			<div class="desk-acts">
				{#if touch}
					<button class="r-btn r-btn-primary" onclick={startCamera} disabled={opening}>
						{cameraState === 'starting' ? m.reading_capture_opening() : m.reading_capture_take()}
					</button>
					<button class="r-btn r-btn-primary" onclick={() => fileInput?.click()} disabled={opening}>
						{m.reading_upload_choose()}
					</button>
				{:else}
					{@render dropzone(m.reading_upload_drop_sub())}
					<button class="r-btn r-btn-ghost small" onclick={startCamera} disabled={opening}>
						{cameraState === 'starting'
							? m.reading_capture_opening()
							: m.reading_capture_use_camera()}
					</button>
				{/if}
				{@render fileField()}
				{@render uploadState()}
				{#if cameraState === 'unavailable'}
					<p class="unavailable">{m.reading_upload_no_camera()}</p>
				{/if}
			</div>
		</div>
	{:else}
		<div class="chrome bottom">
			{#if cameraState === 'live'}
				<button
					class="shutter"
					onclick={shoot}
					disabled={busy}
					aria-label={m.reading_capture_take()}
				>
					<span></span>
				</button>
				{#if pcCamera}
					<label class="zoom">
						<span>{m.reading_capture_zoom()}</span>
						<input type="range" min="1" max="2" step="0.1" bind:value={zoom} />
					</label>
				{/if}
				<button class="r-btn-quiet" onclick={stopCamera}>{m.reading_capture_stop_camera()}</button>
			{:else}
				{@render dropzone(m.reading_capture_drop_sub())}
				{@render fileField()}
				{@render uploadState()}
				{#if cameraState !== 'unavailable'}
					<button class="r-btn r-btn-ghost small" onclick={startCamera}>
						{cameraState === 'starting'
							? m.reading_capture_opening()
							: m.reading_capture_use_camera()}
					</button>
				{:else}
					<p class="unavailable">{m.reading_capture_no_camera()}</p>
				{/if}
			{/if}
		</div>
	{/if}
</div>

<style>
	.frame {
		position: relative;
		display: flex;
		flex-direction: column;
		justify-content: space-between;
		aspect-ratio: 3 / 5;
		max-height: 34rem;
		margin-inline: auto;
		border-radius: 28px;
		overflow: hidden;
		background: var(--r-camera);
		/* The guide and the sharp area are sized from the frame (cqw/cqh), so
		   they fill it at any width instead of sitting small in the middle. */
		container-type: size;
	}
	@media (min-width: 900px) {
		.frame {
			aspect-ratio: 4 / 3;
			/* The whole viewfinder on screen at once, shutter included. */
			max-height: min(82vh, 48rem);
		}
	}
	/* A file first: a panel, not a viewfinder, so it is as high as what is in it. */
	.frame.desk {
		aspect-ratio: auto;
		max-height: none;
		container-type: normal;
		padding-bottom: 1.5rem;
	}
	.desk-body {
		/* Above .focus, which covers the frame even while there is no camera picture. */
		position: relative;
		display: grid;
		justify-items: center;
		align-items: center;
		gap: 1.25rem;
		padding: 0.5rem 1.25rem 0;
	}
	.desk-acts {
		width: 100%;
		max-width: 24rem;
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 0.75rem;
	}
	.desk-body.touch .r-btn {
		width: 100%;
	}
	.frame.desk .dropzone {
		padding: 2.75rem 1.25rem;
	}
	@media (min-width: 700px) {
		.desk-body:has(.reference):not(.touch) {
			grid-template-columns: minmax(0, 1fr) minmax(0, 1.2fr);
		}
	}
	.feed {
		display: none;
		position: absolute;
		inset: 0;
		width: 100%;
		height: 100%;
		object-fit: cover;
	}
	.feed.on {
		display: block;
	}
	/* Zoom (PC only) and the selfie mirror, applied to the pixels alone. */
	.feed {
		transform: scale(var(--zoom, 1));
	}
	.feed.mirror {
		transform: scale(var(--zoom, 1)) scaleX(-1);
	}
	.feed.backdrop {
		/* Blur bleeds transparent at the edges; the extra scale hides it. */
		filter: blur(18px) brightness(0.7);
		transform: scale(calc(var(--zoom, 1) * 1.08)) scaleX(-1);
	}
	.focus {
		position: absolute;
		inset: 0;
	}
	/* The guide's size, shared by the outline and the sharp area. Declared on
	   each user (not on .frame) so the container units resolve against it. */
	.focus,
	.overlay {
		--ring-d: min(66cqh, 76cqw);
		/* As big as the frame allows: the hand is ~0.71:1, so on a tall phone
		   frame the width is what runs out (132cqw ≈ 94% of the width), on a wide
		   desktop frame the height (92%). min() picks whichever binds. */
		--hand-h: min(92cqh, 132cqw);
	}
	/* The sharp feed, faded out past the guide so the blurred copy shows through. */
	.focus.pc {
		--focus-mask: radial-gradient(
			circle at 50% 50%,
			#000 calc(var(--ring-d) * 0.62),
			transparent calc(var(--ring-d) * 0.9)
		);
		-webkit-mask-image: var(--focus-mask);
		mask-image: var(--focus-mask);
	}
	.focus.pc.no-guide {
		--focus-mask: radial-gradient(ellipse 46cqw 46cqh at 50% 50%, #000 80%, transparent 100%);
	}
	/* Everything laid out has to be seen sharp, up to the edges. */
	.focus.pc.layout-guide {
		--focus-mask: none;
	}
	.focus.pc.hand-guide {
		--focus-mask: radial-gradient(
			ellipse calc(var(--hand-h) * 0.5) calc(var(--hand-h) * 0.68) at 50% 50%,
			#000 76%,
			transparent 100%
		);
	}

	.overlay {
		position: absolute;
		inset: 0;
		display: grid;
		place-items: center;
		pointer-events: none;
	}
	/* Not `ring`: that is a Tailwind utility, whose box-shadow drew a second circle. */
	.guide-ring {
		position: relative;
		width: var(--ring-d);
		aspect-ratio: 1;
		border: 2.5px dashed color-mix(in srgb, var(--r-accent) 85%, transparent);
		border-radius: 999px;
		display: grid;
		place-items: center;
	}
	/* The places things lie at. In the viewfinder as large as fits between the title and
	   the shutter, which lie over the picture; beside the file field at a size of its own. */
	.places {
		--over: 4.25rem;
		--under: 8.75rem;
		position: relative;
		width: min(94cqw, calc((100cqh - var(--over) - var(--under)) * var(--aspect)));
		aspect-ratio: var(--aspect);
		translate: 0 calc((var(--over) - var(--under)) / 2);
	}
	.places.reference {
		width: min(100%, calc(17rem * var(--aspect)));
		translate: none;
	}
	.place {
		position: absolute;
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: 0.125rem;
		border: 2px dashed color-mix(in srgb, var(--r-accent) 85%, transparent);
		border-radius: 6px;
		color: var(--r-on-dark);
		text-align: center;
	}
	.on-video .place {
		text-shadow: 0 1px 3px rgba(0, 0, 0, 0.7);
	}
	.place-n {
		font: 600 1.125rem var(--r-font-display);
		line-height: 1;
	}
	.place-label {
		max-width: 100%;
		padding: 0 0.125rem;
		font-size: 0.5625rem;
		line-height: 1.15;
		overflow-wrap: anywhere;
		hyphens: auto;
		color: var(--r-on-dark-75);
	}
	.hand {
		position: relative;
		height: var(--hand-h);
		aspect-ratio: 158 / 222;
	}
	.hand svg {
		width: 100%;
		height: 100%;
		overflow: visible;
	}
	.hand svg.flip {
		transform: scaleX(-1);
	}
	.hand-edge,
	.hand-line {
		fill: none;
		stroke-linecap: round;
		stroke-linejoin: round;
		vector-effect: non-scaling-stroke;
	}
	.hand-edge {
		stroke: color-mix(in srgb, var(--r-accent) 85%, transparent);
		stroke-width: 3;
		stroke-dasharray: 9 6;
		transition: stroke 0.2s ease;
	}
	/* The hand is in place: the outline turns to the "good" colour and goes solid. */
	.hand.fits .hand-edge {
		stroke: var(--r-ok);
		stroke-dasharray: none;
	}
	.hand-line {
		stroke: var(--r-on-dark-35);
		stroke-width: 1.5;
		stroke-dasharray: 4 5;
	}
	/* Sits in the middle of the hand, below the first crease. */
	.hand-label {
		position: absolute;
		top: 62%;
		left: 18%;
		right: 18%;
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 0.25rem;
		text-align: center;
		font-size: 1.125rem;
		color: var(--r-on-dark);
		text-shadow: 0 1px 3px rgba(0, 0, 0, 0.6);
	}
	.auto-hint {
		padding: 0.125rem 0.5rem;
		border-radius: 99px;
		background: color-mix(in srgb, var(--r-dark) 55%, transparent);
		font-size: 0.75rem;
		color: var(--r-on-dark);
		text-shadow: none;
	}
	.hold-bar {
		width: 100%;
		max-width: 7rem;
		height: 5px;
		border-radius: 99px;
		background: var(--r-on-dark-18);
		overflow: hidden;
	}
	.hold-bar span {
		display: block;
		height: 100%;
		background: var(--r-ok);
		transition: width 0.15s linear;
	}
	.hand-marks {
		display: inline-flex;
		gap: 0.375rem;
		margin-left: 0.5rem;
		vertical-align: middle;
	}
	.hand-marks .mark {
		position: static;
		margin: 0;
	}
	.ring-inner {
		width: 64%;
		aspect-ratio: 1;
		border: 1.5px dashed var(--r-on-dark-35);
		border-radius: inherit;
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: 0.25rem;
		text-align: center;
		font-size: 0.8125rem;
		color: var(--r-on-dark-60);
	}
	.glyph {
		font-size: 1.375rem;
		color: color-mix(in srgb, var(--r-accent) 90%, transparent);
	}

	/* One dot per shot, on the ring's line, clockwise from the top: done (the "good"
	   colour), current (the accent, pulsing), still to come (outline). The "which shot
	   am I on" cue. Placed with top/left, because the pulse animates `transform`.
	   Both add: Chromium gets `50% - cos(0deg) * var(--mark-r)` wrong by 2.5px. */
	.mark {
		--mark-r: calc(var(--ring-d) / 2 - 1.25px);
		position: absolute;
		top: calc(50% + sin(var(--angle) - 90deg) * var(--mark-r));
		left: calc(50% + sin(var(--angle)) * var(--mark-r));
		width: 1.125rem;
		height: 1.125rem;
		border-radius: 999px;
		border: 2px dashed color-mix(in srgb, var(--r-on-dark) 40%, transparent);
		margin: -0.5625rem 0 0 -0.5625rem;
	}
	.mark.done {
		background: var(--r-ok);
		border: 2px solid var(--r-camera);
	}
	.mark.now {
		background: var(--r-accent);
		border: 2px solid var(--r-camera);
		animation: r-breathe 1.8s ease-in-out infinite;
	}

	.chrome {
		position: relative;
		padding: 1rem 1.25rem;
		text-align: center;
	}
	/* The guide fills the frame, so the text and controls sit over the subject:
	   a soft scrim keeps them legible. */
	.chrome.top {
		background: linear-gradient(
			to bottom,
			color-mix(in srgb, var(--r-dark) 75%, transparent),
			transparent
		);
	}
	.chrome.bottom {
		background: linear-gradient(
			to top,
			color-mix(in srgb, var(--r-dark) 75%, transparent),
			transparent
		);
	}
	.chrome.bottom {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 0.625rem;
		padding-bottom: 1.5rem;
	}
	/* A wide viewfinder has room beside the places: the title and the shutter go there. */
	@container (min-aspect-ratio: 1 / 1) {
		.places:not(.reference) {
			width: calc(94cqh * var(--aspect));
			translate: none;
		}
		.frame.laid .chrome {
			position: absolute;
			top: 0;
			width: 10.5rem;
			background: none;
		}
		.frame.laid .chrome.top {
			left: 0;
			padding: 1.5rem 0 0 1.5rem;
			text-align: start;
		}
		.frame.laid .chrome.bottom {
			right: 0;
			bottom: 0;
			justify-content: center;
			padding: 1rem;
		}
		.frame.laid .zoom {
			flex-direction: column;
			width: 100%;
		}
		.frame.laid .zoom input {
			width: 100%;
		}
	}
	.frame.laid .detail,
	.frame.laid .drop-sub {
		color: var(--r-on-dark-60);
	}
	.frame.laid .on-video ~ .chrome {
		text-shadow: 0 1px 3px rgba(0, 0, 0, 0.7);
	}
	.counter {
		font-size: 0.6875rem;
		font-weight: 600;
		letter-spacing: 0.08em;
		text-transform: uppercase;
		color: var(--r-on-dark-35);
	}
	.instruction {
		margin: 0.375rem 0 0;
		font-size: 1.0625rem;
		color: var(--r-on-dark);
	}
	.detail {
		margin: 0.1875rem 0 0;
		font-size: 0.6875rem;
		color: var(--r-on-dark-35);
	}

	.shutter {
		width: 4.5rem;
		height: 4.5rem;
		border-radius: 999px;
		border: 4px solid color-mix(in srgb, var(--r-on-dark) 85%, transparent);
		background: none;
		display: grid;
		place-items: center;
		cursor: pointer;
		padding: 0;
	}
	.shutter span {
		width: 3.375rem;
		height: 3.375rem;
		border-radius: 999px;
		background: var(--r-accent);
		transition: transform 0.12s ease;
	}
	.shutter:active span {
		transform: scale(0.9);
	}
	.shutter:disabled {
		opacity: 0.5;
	}

	.dropzone {
		width: 100%;
		padding: 1.125rem 1rem;
		border: 1.5px dashed var(--r-on-dark-35);
		border-radius: 16px;
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 0.25rem;
		cursor: pointer;
		background: color-mix(in srgb, var(--r-on-dark) 4%, transparent);
	}
	.dropzone.dragging {
		border-color: var(--r-accent);
		background: var(--r-accent-soft);
	}
	.drop-line {
		font-size: 0.9375rem;
		color: var(--r-on-dark-60);
	}
	.drop-sub {
		font-size: 0.6875rem;
		color: var(--r-on-dark-35);
	}
	.file-note {
		margin: 0;
		max-width: 22rem;
		font-size: 0.75rem;
		line-height: 1.45;
		text-align: center;
		color: var(--r-on-dark-60);
	}
	.file-note.problem {
		color: var(--r-accent-light);
	}
	.r-btn.small {
		min-height: 2.5rem;
		font-size: 0.8125rem;
	}
	.camdebug {
		position: absolute;
		top: 0.5rem;
		left: 0.5rem;
		z-index: 5;
		margin: 0;
		padding: 0.375rem 0.5rem;
		border-radius: 8px;
		background: rgba(0, 0, 0, 0.7);
		color: #d6f5c9;
		font:
			11px/1.4 ui-monospace,
			monospace;
		white-space: pre;
		pointer-events: none;
	}
	.zoom {
		display: flex;
		align-items: center;
		gap: 0.625rem;
		font-size: 0.6875rem;
		color: var(--r-on-dark-60);
	}
	.zoom input {
		width: 9rem;
		accent-color: var(--r-accent);
	}
	.unavailable {
		margin: 0;
		font-size: 0.6875rem;
		color: var(--r-on-dark-35);
		max-width: 18rem;
	}
</style>
