<script lang="ts">
	/**
	 * "Keep it, or pass it on".
	 *
	 * Three things the user asked for — save, download, share — plus the share
	 * card itself, drawn client-side on a canvas. Client-side because the card is
	 * pure composition (photo + one line + the mark) with no data the browser
	 * lacks, and doing it here means no image pipeline on the server and no
	 * round trip before the sheet can show a preview.
	 *
	 * The link warning is not boilerplate: minting a share slug makes the reading
	 * readable by anyone holding the URL, and the user should decide that with
	 * the consequence in front of them.
	 *
	 * The card wears the agent's look: its colours and fonts are read from the
	 * CSS variables of the surrounding `.reading-app` (the agent's palette), so
	 * nothing here names a colour of its own beyond neutral fallbacks.
	 */
	import { m } from '#lib/paraglide/messages.js';
	import { shareReading, unshareReading, photoUrl } from '#lib/features/readings/index.ts';
	import { useReadingApp } from '#lib/features/readings/context.ts';

	interface Props {
		readingId: string;
		title: string;
		line: string;
		shareSlug: string | null;
		hasPhoto: boolean;
		/** The photo is a picture of what was drawn on the screen. */
		ofDraw?: boolean;
		/** The downloaded card's file name, e.g. `<brand>-<id>.png`. */
		fileName: string;
		onSlugChange: (slug: string | null) => void;
	}
	let {
		readingId,
		title,
		line,
		shareSlug,
		hasPhoto,
		ofDraw = false,
		fileName,
		onSlugChange
	}: Props = $props();

	const app = useReadingApp();

	let canvas = $state<HTMLCanvasElement | null>(null);
	let busy = $state(false);
	let copied = $state(false);
	let error = $state('');

	let shareUrl = $derived(shareSlug ? `${globalThis.location?.origin ?? ''}/r/${shareSlug}` : '');

	// 4:5 — the portrait ratio every social feed crops least.
	const W = 1080;
	const H = 1350;

	/** The look's tokens, resolved where the canvas sits (canvas cannot read var()). */
	function tokens(el: Element) {
		const scope = el.closest('.reading-app') ?? document.documentElement;
		const css = getComputedStyle(scope);
		const v = (name: string, fallback: string) => css.getPropertyValue(name).trim() || fallback;
		return {
			dark: v('--r-dark', '#1f2328'),
			onDark: v('--r-on-dark', '#f4f1ea'),
			accent: v('--r-accent', '#3b6ea5'),
			display: v('--r-font-display', 'Georgia, serif'),
			body: v('--r-font-body', 'system-ui, sans-serif')
		};
	}

	/** `color` at `alpha`, whatever CSS colour syntax it came in. */
	function withAlpha(color: string, alpha: number): string {
		const probe = document.createElement('canvas').getContext('2d', {
			willReadFrequently: true
		});
		if (!probe) return color;
		probe.canvas.width = probe.canvas.height = 1;
		probe.fillStyle = color;
		probe.fillRect(0, 0, 1, 1);
		const [r, g, b] = probe.getImageData(0, 0, 1, 1).data;
		return `rgba(${r}, ${g}, ${b}, ${alpha})`;
	}

	async function draw() {
		const ctx = canvas?.getContext('2d');
		if (!ctx || !canvas) return;
		const look = tokens(canvas);

		ctx.fillStyle = look.dark;
		ctx.fillRect(0, 0, W, H);

		if (hasPhoto) {
			try {
				const img = await loadImage(photoUrl(readingId, 0));
				// The photo fills the top 60% of the card and is cut off there; a draw is shown
				// whole, it is all of it the subject.
				const boxH = H * 0.6;
				const fit = ofDraw ? Math.min : Math.max;
				const scale = fit(W / img.width, boxH / img.height);
				const w = img.width * scale;
				const h = img.height * scale;
				ctx.save();
				ctx.beginPath();
				ctx.rect(0, 0, W, boxH);
				ctx.clip();
				ctx.drawImage(img, (W - w) / 2, (boxH - h) / 2, w, h);
				ctx.restore();
				if (!ofDraw) {
					// Fade it into the card's ground so the text below has somewhere to sit.
					const fade = ctx.createLinearGradient(0, boxH * 0.45, 0, boxH);
					fade.addColorStop(0, withAlpha(look.dark, 0));
					fade.addColorStop(1, look.dark);
					ctx.fillStyle = fade;
					ctx.fillRect(0, boxH * 0.45, W, boxH * 0.55);
				}
			} catch {
				/* no photo on the card — the words still carry it */
			}
		}

		ctx.textAlign = 'center';
		ctx.fillStyle = look.accent;
		ctx.font = `600 30px ${look.body}`;
		ctx.fillText(app.t('brand', m.reading_brand()).toUpperCase(), W / 2, H * 0.68);

		ctx.fillStyle = look.onDark;
		ctx.font = `58px ${look.display}`;
		wrap(ctx, title, W / 2, H * 0.755, W - 160, 70);

		ctx.fillStyle = withAlpha(look.onDark, 0.62);
		ctx.font = `34px ${look.body}`;
		wrap(ctx, line, W / 2, H * 0.9, W - 200, 46);
	}

	function loadImage(src: string): Promise<HTMLImageElement> {
		return new Promise((resolve, reject) => {
			const img = new Image();
			img.onload = () => resolve(img);
			img.onerror = reject;
			img.src = src; // same-origin: the canvas stays untainted and exportable
		});
	}

	function wrap(
		ctx: CanvasRenderingContext2D,
		text: string,
		x: number,
		y: number,
		max: number,
		lh: number
	) {
		const words = (text || '').split(' ');
		const lines: string[] = [];
		let current = '';
		for (const word of words) {
			const next = current ? `${current} ${word}` : word;
			if (ctx.measureText(next).width > max && current) {
				lines.push(current);
				current = word;
			} else {
				current = next;
			}
		}
		if (current) lines.push(current);
		lines.slice(0, 4).forEach((l, i) => ctx.fillText(l, x, y + i * lh));
	}

	$effect(() => {
		if (canvas) void draw();
	});

	function cardBlob(): Promise<Blob | null> {
		return new Promise((resolve) => canvas?.toBlob(resolve, 'image/png') ?? resolve(null));
	}

	async function download() {
		const blob = await cardBlob();
		if (!blob) return;
		const url = URL.createObjectURL(blob);
		const a = document.createElement('a');
		a.href = url;
		a.download = fileName;
		a.click();
		URL.revokeObjectURL(url);
	}

	async function mintLink() {
		busy = true;
		error = '';
		try {
			const info = await shareReading(readingId);
			onSlugChange(info.share_slug);
		} catch (e) {
			error = (e as Error).message;
		} finally {
			busy = false;
		}
	}

	async function revokeLink() {
		busy = true;
		try {
			await unshareReading(readingId);
			onSlugChange(null);
		} catch (e) {
			error = (e as Error).message;
		} finally {
			busy = false;
		}
	}

	async function shareOut() {
		const blob = await cardBlob();
		const file = blob ? new File([blob], 'reading.png', { type: 'image/png' }) : null;
		const payload: ShareData = { title, text: line, url: shareUrl || undefined };
		// Share the card as a file where the platform supports it; fall back to
		// text + link, then to copying the link.
		if (file && navigator.canShare?.({ files: [file] })) {
			try {
				await navigator.share({ ...payload, files: [file] });
				return;
			} catch {
				/* dismissed */
			}
		}
		if (navigator.share) {
			try {
				await navigator.share(payload);
				return;
			} catch {
				/* dismissed */
			}
		}
		await copyLink();
	}

	async function copyLink() {
		if (!shareUrl) return;
		await navigator.clipboard?.writeText(shareUrl);
		copied = true;
		setTimeout(() => (copied = false), 1800);
	}
</script>

<section class="sheet">
	<h2 class="r-display heading">{m.reading_share_heading()}</h2>

	<canvas
		bind:this={canvas}
		width={W}
		height={H}
		class="preview"
		aria-label={ofDraw ? m.reading_share_card_alt_drawn() : m.reading_share_card_alt()}
	></canvas>

	<div class="actions">
		<button class="r-btn r-btn-primary" onclick={shareOut} disabled={busy}>
			{m.reading_share_card()}
		</button>
		<button class="r-btn r-btn-ghost" onclick={download} disabled={busy}>
			{m.reading_share_download()}
		</button>
	</div>

	{#if shareSlug}
		<div class="link">
			<code>{shareUrl}</code>
			<button class="r-btn-quiet" onclick={copyLink}>
				{copied ? m.reading_share_copied() : m.reading_share_copy()}
			</button>
		</div>
		<button class="r-btn-quiet revoke" onclick={revokeLink} disabled={busy}>
			{m.reading_share_revoke()}
		</button>
		<p class="warn">{m.reading_share_public_warning()}</p>
	{:else}
		<button class="r-btn r-btn-ghost wide" onclick={mintLink} disabled={busy}>
			{m.reading_share_make_link()}
		</button>
		<p class="warn">{m.reading_share_public_warning()}</p>
	{/if}

	{#if error}<p class="error">{error}</p>{/if}
</section>

<style>
	.sheet {
		display: flex;
		flex-direction: column;
		gap: 0.75rem;
	}
	.heading {
		margin: 0;
		font-size: 1.3125rem;
	}
	.preview {
		width: 100%;
		max-width: 15rem;
		height: auto;
		align-self: center;
		border-radius: 16px;
		border: 1.5px solid var(--r-ink-12);
		background: var(--r-dark);
	}
	.actions {
		display: flex;
		gap: 0.625rem;
	}
	.actions :global(.r-btn) {
		flex: 1;
	}
	.wide {
		width: 100%;
	}
	.link {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		padding: 0.5rem 0.875rem;
		border: 1.5px solid color-mix(in srgb, var(--r-ink) 25%, transparent);
		border-radius: 999px;
	}
	.link code {
		flex: 1;
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		font-size: 0.6875rem;
		color: var(--r-ink-60);
	}
	.link .r-btn-quiet {
		color: var(--r-accent-deep);
		font-weight: 600;
	}
	.revoke {
		align-self: center;
	}
	.warn,
	.error {
		margin: 0;
		font-size: 0.6875rem;
		line-height: 1.4;
		text-align: center;
		color: var(--r-ink-45);
	}
	.error {
		color: var(--r-accent-deep);
	}
</style>
