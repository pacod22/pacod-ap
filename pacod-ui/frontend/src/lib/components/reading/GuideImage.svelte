<script lang="ts">
	/**
	 * How to take the photos, shown before the camera opens: the kind's guide
	 * picture (`guide.svg` in the agent's reading spec) in a framed tile, and its
	 * caption below.
	 *
	 * The SVG is shown through <img> as a data URL, never inlined: an image cannot
	 * run script or reach the page, so a spec's picture cannot do anything but be
	 * looked at. It can still animate itself (CSS or SMIL inside the SVG).
	 */
	import { svgDataUrl } from '#lib/features/readings/index.ts';

	interface Props {
		/** The guide picture's SVG source; empty → no picture, caption only. */
		svg: string;
		caption: string;
	}
	let { svg, caption }: Props = $props();

	let src = $derived(svgDataUrl(svg));
</script>

{#if src || caption}
	<figure class="guide">
		{#if src}
			<div class="tile">
				<img {src} alt="" />
			</div>
		{/if}
		{#if caption}
			<figcaption class="caption r-hand">{caption}</figcaption>
		{/if}
	</figure>
{/if}

<style>
	.guide {
		margin: 1rem 0;
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 0.5rem;
	}
	.tile {
		width: 100%;
		max-width: 22rem;
		aspect-ratio: 4 / 3;
		display: grid;
		place-items: center;
		padding: 0.75rem;
		border: 1.5px dashed color-mix(in srgb, var(--r-ink) 30%, transparent);
		border-radius: var(--r-radius-tile);
		background: var(--r-raised);
		box-shadow: var(--r-shadow);
	}
	.tile img {
		display: block;
		width: 100%;
		height: 100%;
		object-fit: contain;
	}
	.caption {
		margin: 0;
		text-align: center;
		font-size: 1.0625rem;
		color: var(--r-ink-60);
	}
</style>
