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
	 *
	 * Things laid out at places of their own (every symbol has a `position`) are framed and
	 * numbered instead of ringed and named: they lie side by side, where the names would
	 * run into each other. The rows below say which number is what.
	 *
	 * With `onOpen`, a symbol that is an entry of the agent's library opens it.
	 */
	import { m } from '#lib/paraglide/messages.js';
	import type { ReadingSymbol } from '#lib/features/readings/index.ts';
	import { useReadingApp } from '#lib/features/readings/context.ts';

	interface Props {
		src: string;
		alt: string;
		symbols: ReadingSymbol[];
		/** Which photo this is — only symbols pointing at it are drawn. */
		photoIndex?: number;
		/** The name of the place a symbol lies at ('' for none). */
		place?: (symbol: ReadingSymbol) => string;
		/** The number of that place; without it, the symbol's own in the list. */
		number?: (symbol: ReadingSymbol) => number;
		onOpen?: (symbol: ReadingSymbol) => void;
	}
	let { src, alt, symbols, photoIndex = 0, place, number, onOpen }: Props = $props();

	const app = useReadingApp();
	const opens = (s: ReadingSymbol) => !!onOpen && !!s.entry;

	const laid = $derived(symbols.length > 1 && symbols.every((s) => s.position));
	const no = (s: ReadingSymbol, i: number) => number?.(s) || i + 1;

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
				{#if laid}
					<rect
						x={s.box!.x}
						y={s.box!.y}
						width={s.box!.w}
						height={s.box!.h}
						rx="0.015"
						class="mark"
						class:dim={active !== null && active !== i}
						style="--tint:var(--r-accent)"
					/>
				{:else}
					<ellipse
						cx={s.box!.x + s.box!.w / 2}
						cy={s.box!.y + s.box!.h / 2}
						rx={s.box!.w / 2}
						ry={s.box!.h / 2}
						class="mark"
						class:dim={active !== null && active !== i}
						style="--tint:{TINTS[n % TINTS.length]}"
					/>
				{/if}
			{/each}
		</svg>
		<!-- Labels live outside the SVG so they keep their real font size
		     (a non-uniform viewBox scale would distort text). -->
		{#each drawn as { s, i }, n (i)}
			{#if laid}
				<span
					class="badge"
					class:dim={active !== null && active !== i}
					style="left:{s.box!.x * 100}%; top:{s.box!.y * 100}%">{no(s, i)}</span
				>
			{:else}
				<span
					class="tag r-hand"
					class:dim={active !== null && active !== i}
					style="left:{(s.box!.x + s.box!.w) * 100}%; top:{s.box!.y * 100}%; --tint:{TINTS[
						n % TINTS.length
					]}"
				>
					{s.name}
				</span>
			{/if}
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
					class:opens={opens(s)}
					aria-haspopup={opens(s) ? 'dialog' : undefined}
					onclick={() => {
						if (opens(s)) onOpen?.(s);
						else active = active === i ? null : i;
					}}
				>
					{#if laid && place?.(s)}
						<span class="at">{no(s, i)} · {place(s)}</span>
					{:else if laid}
						<span>{no(s, i)} · </span>
					{/if}
					<strong>{s.name}</strong>
					{#if s.reversed}
						<span>({app.t('symbol_reversed', m.reading_symbol_reversed())})</span>
					{/if}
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
	.badge {
		position: absolute;
		margin: 0.25rem;
		min-width: 1.375rem;
		height: 1.375rem;
		border-radius: 999px;
		background: var(--r-accent);
		color: var(--r-on-accent);
		font: 600 0.75rem / 1.375rem var(--r-font-body);
		text-align: center;
		pointer-events: none;
		transition: opacity 0.18s ease;
	}
	.badge.dim,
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
	.chip .at {
		display: block;
		font-size: 0.625rem;
	}
	/* One that opens reads as a row of its own, with a mark that it leads somewhere. */
	.chip.opens {
		position: relative;
		width: 100%;
		padding: 0.625rem 2rem 0.625rem 0.875rem;
		border-radius: var(--r-radius-tile);
		font-size: 0.8125rem;
		line-height: 1.4;
		text-align: left;
	}
	.chip.opens::after {
		content: '›';
		position: absolute;
		right: 0.875rem;
		top: 50%;
		transform: translateY(-50%);
		font-size: 1.125rem;
	}
	li:has(.opens) {
		width: 100%;
	}
	.chip.on,
	.chip:hover {
		background: color-mix(in srgb, var(--r-accent) 24%, transparent);
	}
</style>
