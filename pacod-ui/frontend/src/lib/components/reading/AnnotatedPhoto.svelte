<script lang="ts">
	/**
	 * The photo, marked.
	 *
	 * The photo with the reader's symbols ringed on it. Boxes arrive normalised
	 * 0..1, so the overlay is a `viewBox="0 0 1 1"` SVG stretched over the image —
	 * correct at every rendered size with no measurement and no resize listener.
	 *
	 * Symbols without a box (the reader declined to localise) are not lost: they
	 * fall through to the chip row below, which is also the whole annotation UI
	 * on the share page where there may be no photo at all.
	 */
	import type { ReadingSymbol } from '#lib/features/readings/index.ts';

	interface Props {
		src: string;
		alt: string;
		symbols: ReadingSymbol[];
		/** Which photo this is — only symbols pointing at it are drawn. */
		photoIndex?: number;
	}
	let { src, alt, symbols, photoIndex = 0 }: Props = $props();

	let active = $state<number | null>(null);

	let drawn = $derived(
		symbols.map((s, i) => ({ s, i })).filter(({ s }) => s.box && s.photo_index === photoIndex)
	);
	// Alternate the accent and the "good" colour so adjacent rings stay distinguishable.
	const TINTS = ['var(--r-accent)', 'var(--r-ok)'];
</script>

<figure class="wrap">
	<img {src} {alt} loading="lazy" />
	{#if drawn.length}
		<svg class="marks" viewBox="0 0 1 1" preserveAspectRatio="none" aria-hidden="true">
			{#each drawn as { s, i }, n (i)}
				<ellipse
					cx={s.box!.x + s.box!.w / 2}
					cy={s.box!.y + s.box!.h / 2}
					rx={s.box!.w / 2}
					ry={s.box!.h / 2}
					class="mark"
					class:dim={active !== null && active !== i}
					style="--tint:{TINTS[n % TINTS.length]}"
				/>
			{/each}
		</svg>
		<!-- Labels live outside the SVG so they keep their real font size
		     (a non-uniform viewBox scale would distort text). -->
		{#each drawn as { s, i }, n (i)}
			<span
				class="tag r-hand"
				class:dim={active !== null && active !== i}
				style="left:{(s.box!.x + s.box!.w) * 100}%; top:{s.box!.y * 100}%; --tint:{TINTS[
					n % TINTS.length
				]}"
			>
				{s.name}
			</span>
		{/each}
	{/if}
</figure>

{#if symbols.length}
	<ul class="chips">
		{#each symbols as s, i (i)}
			<li>
				<button
					class="chip"
					class:on={active === i}
					onmouseenter={() => (active = i)}
					onmouseleave={() => (active = null)}
					onfocus={() => (active = i)}
					onblur={() => (active = null)}
					onclick={() => (active = active === i ? null : i)}
				>
					<strong>{s.name}</strong>
					{#if s.meaning}<span> · {s.meaning}</span>{/if}
				</button>
			</li>
		{/each}
	</ul>
{/if}

<style>
	.wrap {
		position: relative;
		margin: 0;
		border-radius: 18px;
		overflow: hidden;
		background: color-mix(in srgb, var(--r-ink) 5%, transparent);
		border: 1px solid var(--r-ink-12);
	}
	img {
		display: block;
		width: 100%;
		height: auto;
	}
	.marks {
		position: absolute;
		inset: 0;
		width: 100%;
		height: 100%;
		pointer-events: none;
	}
	.mark {
		fill: none;
		stroke: var(--tint);
		/* vector-effect keeps the ring the same visual weight however the
		   non-uniform viewBox scales it. */
		stroke-width: 2;
		vector-effect: non-scaling-stroke;
		transition: opacity 0.18s ease;
	}
	.mark.dim {
		opacity: 0.25;
	}
	.tag {
		position: absolute;
		transform: translate(0.375rem, -0.25rem);
		font-size: 0.8125rem;
		color: var(--tint);
		text-shadow: 0 1px 3px color-mix(in srgb, var(--r-raised) 90%, transparent);
		pointer-events: none;
		transition: opacity 0.18s ease;
		white-space: nowrap;
	}
	.tag.dim {
		opacity: 0.3;
	}

	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: 0.5rem;
		list-style: none;
		margin: 0.875rem 0 0;
		padding: 0;
	}
	.chip {
		border: none;
		border-radius: 999px;
		padding: 0.375rem 0.75rem;
		background: var(--r-accent-soft);
		color: var(--r-accent-deep);
		font: 600 0.6875rem var(--r-font-body);
		cursor: pointer;
		transition: background 0.15s ease;
	}
	.chip span {
		font-weight: 400;
		opacity: 0.85;
	}
	.chip.on,
	.chip:hover {
		background: color-mix(in srgb, var(--r-accent) 24%, transparent);
	}
</style>
