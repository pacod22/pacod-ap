<script lang="ts">
	/**
	 * Trim a captured photo down to the part the reading is about before it is
	 * sent.
	 *
	 * A phone photo is mostly table, sleeve and floor; the subject is a fraction
	 * of the frame. Cropping here (rather than asking the model to find it) means
	 * the pixels that matter arrive at full resolution instead of being downsampled
	 * along with the room around them.
	 *
	 * The crop rect is held in NORMALISED coordinates (0–1 of the image, not of
	 * the screen), so it survives a rotation or a resize without recomputation and
	 * maps to source pixels by a single multiply. The image is laid out inside a
	 * box sized to its own aspect ratio rather than with `object-fit: contain`,
	 * which keeps the letterbox out of the pointer maths entirely — the box IS the
	 * picture, so a pointer offset within it is already image space.
	 */
	import { m } from '#lib/paraglide/messages.js';

	interface Props {
		/** Object URL of the ORIGINAL photo — cropping is always from the full frame. */
		src: string;
		/** The slot's crop (`crop` in the agent's reading spec): 'round' and 'square'
		 *  open on a centred square ('round' also draws a round guide), 'free' on
		 *  nearly the whole frame. */
		crop: 'round' | 'square' | 'free';
		/** What to keep in the frame, in the kind's own words. */
		hint: string;
		/** Caption for the shot being cropped, e.g. "Photo 2". */
		label: string;
		/** True when this shot is already cropped, which offers the way back. */
		cropped: boolean;
		onApply: (blob: Blob) => void;
		onRestore: () => void;
		onCancel: () => void;
	}
	let { src, crop, hint, label, cropped, onApply, onRestore, onCancel }: Props = $props();

	interface Rect {
		x: number;
		y: number;
		w: number;
		h: number;
	}

	let img = $state<HTMLImageElement | null>(null);
	let stage = $state<HTMLElement | null>(null);
	let natural = $state({ w: 0, h: 0 });
	let stageSize = $state({ w: 0, h: 0 });
	let rect = $state<Rect>({ x: 0.1, y: 0.1, w: 0.8, h: 0.8 });
	let busy = $state(false);

	/** The picture's on-screen size: contain-fit, computed rather than delegated. */
	let box = $derived.by(() => {
		if (!natural.w || !natural.h || !stageSize.w || !stageSize.h) return { w: 0, h: 0 };
		const scale = Math.min(stageSize.w / natural.w, stageSize.h / natural.h);
		return { w: natural.w * scale, h: natural.h * scale };
	});

	// A crop can never be smaller than this fraction of the image, in either axis.
	// Sized against the GRIPS, not against taste: four thumb-sized handles on a
	// rect much smaller than this cover it completely, leaving no body left to
	// drag. On any real photo 15% is still hundreds of pixels.
	const MIN = 0.15;

	function onImageLoad() {
		if (!img) return;
		// `naturalWidth/Height` are the EXIF-ORIENTED dimensions, and `drawImage`
		// samples in that same oriented space — so a portrait phone photo needs no
		// rotation handling here, as long as everything stays on this one
		// HTMLImageElement (`createImageBitmap` would NOT match: it ignores EXIF
		// by default).
		natural = { w: img.naturalWidth, h: img.naturalHeight };
		if (crop === 'free') {
			// No shape to suggest: open on nearly the whole frame.
			rect = { x: 0.05, y: 0.05, w: 0.9, h: 0.9 };
			return;
		}
		// Open on a centred square: a round or square subject is roughly square,
		// so this is a suggestion, not just a default.
		const side = 0.82 * Math.min(natural.w, natural.h);
		rect = {
			x: (natural.w - side) / 2 / natural.w,
			y: (natural.h - side) / 2 / natural.h,
			w: side / natural.w,
			h: side / natural.h
		};
	}

	$effect(() => {
		const el = stage;
		if (!el) return;
		const ro = new ResizeObserver(([entry]) => {
			const r = entry.contentRect;
			stageSize = { w: r.width, h: r.height };
		});
		ro.observe(el);
		return () => ro.disconnect();
	});

	// ---- Dragging ------------------------------------------------------------
	const GRIPS = ['nw', 'ne', 'sw', 'se'] as const;
	type Grip = 'move' | (typeof GRIPS)[number];
	let drag: { grip: Grip; px: number; py: number; start: Rect } | null = null;

	function begin(e: PointerEvent, grip: Grip) {
		if (!box.w || !box.h) return;
		(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
		e.preventDefault();
		drag = { grip, px: e.clientX, py: e.clientY, start: { ...rect } };
	}

	function move(e: PointerEvent) {
		if (!drag || !box.w || !box.h) return;
		// Screen pixels → normalised image units. The box is the picture, so the
		// only conversion needed is a divide by its rendered size.
		const dx = (e.clientX - drag.px) / box.w;
		const dy = (e.clientY - drag.py) / box.h;
		const s = drag.start;

		if (drag.grip === 'move') {
			rect = {
				...s,
				x: clamp(s.x + dx, 0, 1 - s.w),
				y: clamp(s.y + dy, 0, 1 - s.h)
			};
			return;
		}

		// Corners move one edge pair; the opposite edges stay pinned.
		let { x, y, w, h } = s;
		const west = drag.grip === 'nw' || drag.grip === 'sw';
		const north = drag.grip === 'nw' || drag.grip === 'ne';

		if (west) {
			const nx = clamp(s.x + dx, 0, s.x + s.w - MIN);
			w = s.x + s.w - nx;
			x = nx;
		} else {
			w = clamp(s.w + dx, MIN, 1 - s.x);
		}
		if (north) {
			const ny = clamp(s.y + dy, 0, s.y + s.h - MIN);
			h = s.y + s.h - ny;
			y = ny;
		} else {
			h = clamp(s.h + dy, MIN, 1 - s.y);
		}
		rect = { x, y, w, h };
	}

	function end(e: PointerEvent) {
		if (!drag) return;
		(e.currentTarget as HTMLElement).releasePointerCapture?.(e.pointerId);
		drag = null;
	}

	function clamp(v: number, lo: number, hi: number) {
		return Math.min(Math.max(v, lo), hi);
	}

	// Arrow keys nudge, Shift+arrows resize — a keyboard user cannot drag, and
	// this is the only control in the reading that is otherwise pointer-only.
	function onKey(e: KeyboardEvent) {
		const step = e.altKey ? 0.01 : 0.04;
		const dx = e.key === 'ArrowLeft' ? -step : e.key === 'ArrowRight' ? step : 0;
		const dy = e.key === 'ArrowUp' ? -step : e.key === 'ArrowDown' ? step : 0;
		if (!dx && !dy) return;
		e.preventDefault();
		if (e.shiftKey) {
			rect = {
				...rect,
				w: clamp(rect.w + dx, MIN, 1 - rect.x),
				h: clamp(rect.h + dy, MIN, 1 - rect.y)
			};
		} else {
			rect = {
				...rect,
				x: clamp(rect.x + dx, 0, 1 - rect.w),
				y: clamp(rect.y + dy, 0, 1 - rect.h)
			};
		}
	}

	function reset() {
		onImageLoad();
	}

	async function apply() {
		if (!img || !natural.w || busy) return;
		busy = true;
		try {
			const sx = Math.round(rect.x * natural.w);
			const sy = Math.round(rect.y * natural.h);
			// Clamped to the source, not just rounded: a rect flush against the right
			// or bottom edge rounds one pixel past it, and `drawImage` pads the
			// overshoot with transparent black — a dark hairline down the crop.
			const sw = Math.max(1, Math.min(Math.round(rect.w * natural.w), natural.w - sx));
			const sh = Math.max(1, Math.min(Math.round(rect.h * natural.h), natural.h - sy));
			const canvas = document.createElement('canvas');
			canvas.width = sw;
			canvas.height = sh;
			canvas.getContext('2d')?.drawImage(img, sx, sy, sw, sh, 0, 0, sw, sh);
			const blob = await new Promise<Blob | null>((resolve) =>
				// JPEG at the same quality the shutter produces, so a cropped shot and
				// an uncropped one are the same kind of file downstream.
				canvas.toBlob(resolve, 'image/jpeg', 0.92)
			);
			if (blob) onApply(blob);
		} finally {
			busy = false;
		}
	}

	function onWindowKey(e: KeyboardEvent) {
		if (e.key === 'Escape') onCancel();
	}

	let pct = $derived({
		left: `${rect.x * 100}%`,
		top: `${rect.y * 100}%`,
		width: `${rect.w * 100}%`,
		height: `${rect.h * 100}%`
	});
</script>

<svelte:window onkeydown={onWindowKey} />

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<div class="scrim r-dark" role="dialog" aria-modal="true" aria-label={m.reading_crop_title()}>
	<header class="head">
		<p class="r-eyebrow">{label}</p>
		<h2 class="r-display title">{m.reading_crop_title()}</h2>
		{#if hint}<p class="hint">{hint}</p>{/if}
	</header>

	<div class="stage" bind:this={stage}>
		<div class="box" style="width:{box.w}px;height:{box.h}px">
			<img {src} alt={label} bind:this={img} onload={onImageLoad} />

			{#if box.w}
				<!-- Four shades around the keep-area: the darkened part is what goes. -->
				<div class="shade" style="left:0;top:0;right:0;height:{pct.top}"></div>
				<div class="shade" style="left:0;top:calc({pct.top} + {pct.height});right:0;bottom:0"></div>
				<div class="shade" style="left:0;top:{pct.top};width:{pct.left};height:{pct.height}"></div>
				<div
					class="shade"
					style="left:calc({pct.left} + {pct.width});top:{pct.top};right:0;height:{pct.height}"
				></div>

				<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
				<div
					class="crop"
					style="left:{pct.left};top:{pct.top};width:{pct.width};height:{pct.height}"
					role="group"
					aria-label={m.reading_crop_area()}
					tabindex="0"
					onpointerdown={(e) => begin(e, 'move')}
					onpointermove={move}
					onpointerup={end}
					onpointercancel={end}
					onkeydown={onKey}
				>
					<!-- The viewfinder's ring, echoed here as a GUIDE only. It is not the
					     crop: what is kept is the rectangle, and drawing the ring as the
					     boundary would promise a circular cut we do not make. -->
					{#if crop !== 'free'}
						<span class="guide" class:round={crop === 'round'} aria-hidden="true"></span>
					{/if}

					{#each GRIPS as grip (grip)}
						<!-- svelte-ignore a11y_no_static_element_interactions -->
						<span
							class="grip {grip}"
							onpointerdown={(e) => {
								e.stopPropagation();
								begin(e, grip);
							}}
							onpointermove={move}
							onpointerup={end}
							onpointercancel={end}
						></span>
					{/each}
				</div>
			{/if}
		</div>
	</div>

	<footer class="acts">
		<button class="r-btn r-btn-primary grow" onclick={apply} disabled={busy || !box.w}>
			{m.reading_crop_apply()}
		</button>
		<div class="quiet-row">
			<button class="r-btn-quiet" onclick={reset}>{m.reading_crop_reset()}</button>
			{#if cropped}
				<button class="r-btn-quiet" onclick={onRestore}>{m.reading_crop_full()}</button>
			{/if}
			<button class="r-btn-quiet" onclick={onCancel}>{m.reading_crop_cancel()}</button>
		</div>
	</footer>
</div>

<style>
	.scrim {
		position: fixed;
		inset: 0;
		/* Above the cookie-consent banner (z-index 200): it is fixed to the bottom
		   of the viewport, and a first-time visitor would otherwise find it sitting
		   on top of the Apply button with no way to scroll past it. */
		z-index: 300;
		display: flex;
		flex-direction: column;
		gap: 0.75rem;
		padding: 1rem 1rem max(1.25rem, env(safe-area-inset-bottom));
		overflow: auto;
	}
	.head {
		flex: none;
		text-align: center;
	}
	.title {
		margin: 0.25rem 0 0;
		font-size: 1.25rem;
		color: var(--r-on-dark);
	}
	.hint {
		margin: 0.25rem 0 0;
		font-size: 0.75rem;
		color: var(--r-on-dark-35);
	}

	.stage {
		flex: 1;
		min-height: 12rem;
		display: grid;
		place-items: center;
		overflow: hidden;
	}
	.box {
		position: relative;
		max-width: 100%;
		max-height: 100%;
		/* Until the image has loaded the box is 0×0; keep it from collapsing the
		   stage's grid in a way that makes the ResizeObserver oscillate. */
		border-radius: 6px;
		overflow: hidden;
	}
	.box img {
		display: block;
		width: 100%;
		height: 100%;
		user-select: none;
		-webkit-user-drag: none;
	}

	.shade {
		position: absolute;
		background: color-mix(in srgb, var(--r-dark) 62%, transparent);
		pointer-events: none;
	}

	.crop {
		position: absolute;
		border: 2px solid var(--r-accent);
		box-shadow: 0 0 0 1px var(--r-on-dark-35) inset;
		cursor: move;
		/* Without this the browser's own pan/zoom gesture swallows the drag on a
		   touch screen and the rect never moves. */
		touch-action: none;
	}
	.guide {
		position: absolute;
		inset: 6%;
		border: 1.5px dashed color-mix(in srgb, var(--r-on-dark) 40%, transparent);
		pointer-events: none;
	}
	.guide.round {
		border-radius: 999px;
	}
	.crop:focus-visible {
		outline: 2px solid var(--r-on-dark);
		outline-offset: 2px;
	}

	.grip {
		position: absolute;
		width: 2.75rem;
		height: 2.75rem;
		touch-action: none;
		/* The light ink, not the accent: an accent bracket sitting on the accent
		   border of the rect disappears into it, and the corners stop reading as
		   things you can grab.
		   The visible corner is small; the hit area is thumb-sized. */
		background:
			linear-gradient(var(--r-on-dark), var(--r-on-dark)) no-repeat,
			linear-gradient(var(--r-on-dark), var(--r-on-dark)) no-repeat;
		background-size:
			1.125rem 4px,
			4px 1.125rem;
	}
	.grip.nw {
		left: -0.5rem;
		top: -0.5rem;
		cursor: nwse-resize;
		background-position:
			0.375rem 0.375rem,
			0.375rem 0.375rem;
	}
	.grip.ne {
		right: -0.5rem;
		top: -0.5rem;
		cursor: nesw-resize;
		background-position:
			right 0.375rem top 0.375rem,
			right 0.375rem top 0.375rem;
	}
	.grip.sw {
		left: -0.5rem;
		bottom: -0.5rem;
		cursor: nesw-resize;
		background-position:
			left 0.375rem bottom 0.375rem,
			left 0.375rem bottom 0.375rem;
	}
	.grip.se {
		right: -0.5rem;
		bottom: -0.5rem;
		cursor: nwse-resize;
		background-position:
			right 0.375rem bottom 0.375rem,
			right 0.375rem bottom 0.375rem;
	}

	.acts {
		flex: none;
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 0.5rem;
	}
	.grow {
		width: 100%;
		max-width: 22rem;
	}
	.quiet-row {
		display: flex;
		flex-wrap: wrap;
		justify-content: center;
		gap: 0.75rem;
	}
</style>
