<script lang="ts">
	/**
	 * Drawing on the screen instead of taking a photo: the kind's library as a deck, face
	 * down, and the empty places of the kind's layout above it. Whatever is taken turns over
	 * and goes to the next place; what has been drawn stays, and only shuffling starts over.
	 *
	 * The page owns the deck and what was taken from it, so that the way back from the
	 * question leads to the same draw. `onDone` gets the draw and a picture of it, which is
	 * stored where a photo would be (compose.ts).
	 */
	import { onDestroy, tick } from 'svelte';
	import { m } from '#lib/paraglide/messages.js';
	import {
		svgDataUrl,
		type DrawnThing,
		type DrawSpec,
		type KindSpec,
		type LayoutSpec,
		type LibraryEntryHead
	} from '#lib/features/readings/index.ts';
	import { composeDraw, loadPicture } from '#lib/features/readings/compose.ts';
	import { drawnThings, frameOf, moveInDeck, type Face } from '#lib/features/readings/draw.ts';
	import { useReadingApp } from '#lib/features/readings/context.ts';

	interface Props {
		kind: KindSpec & { draw: DrawSpec; layout: LayoutSpec };
		entries: LibraryEntryHead[];
		deck: Face[];
		/** Where in the deck the things were taken, in the order they were. */
		taken: number[];
		onShuffle: () => void;
		onDone: (drawn: DrawnThing[], picture: Blob) => void;
	}
	let { kind, entries, deck, taken = $bindable(), onShuffle, onDone }: Props = $props();

	const app = useReadingApp();
	const places = $derived(kind.layout.positions);
	const byId = $derived(new Map(entries.map((e) => [e.id, e])));
	const frames = $derived(places.map((p) => frameOf(p, kind.layout, kind.draw.aspect)));
	const lying = $derived(
		taken.map((at, i) => ({
			at,
			frame: frames[i],
			place: app.l(places[i].label, places[i].id),
			name: app.l(byId.get(deck[at].entry)?.name, deck[at].entry),
			image: byId.get(deck[at].entry)?.image ?? '',
			reversed: deck[at].reversed
		}))
	);
	const done = $derived(taken.length === places.length);
	const reversedWord = $derived(app.t('symbol_reversed', m.reading_symbol_reversed()));
	const told = (c: (typeof lying)[number], i: number) =>
		`${i + 1} · ${c.place}: ${c.name}${c.reversed ? ` (${reversedWord})` : ''}`;

	/** The one being turned over: its picture is on the way. */
	let turning = $state<number | null>(null);
	let finishing = $state(false);
	let failed = $state(false);
	/** The one the arrow keys are at: the deck is one stop for the Tab key, not one per card. */
	let at = $state(0);
	let deckEl = $state<HTMLElement | null>(null);
	let doneEl = $state<HTMLElement | null>(null);

	/** Left while a picture was on its way: the page may show the same draw anew by the time it
	 *  arrives, and must not get it from here as well. */
	let gone = false;
	onDestroy(() => (gone = true));

	const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
	/** Where the last one taken lay on the screen, for its way to its place. */
	let origin: { at: number; box: DOMRect } | null = null;

	async function take(i: number, button: HTMLElement) {
		if (turning !== null || done || taken.includes(i)) return;
		const from = deck;
		turning = i;
		failed = false;
		at = i;
		try {
			// Fetched only now: which one it is, is not known before it is taken.
			const image = byId.get(deck[i].entry)?.image;
			if (image) await loadPicture(image);
			if (gone || deck !== from) return;
			origin = { at: i, box: (button.firstElementChild ?? button).getBoundingClientRect() };
			taken = [...taken, i];
			if (done) {
				await tick();
				doneEl?.focus();
			}
		} catch {
			failed = true;
		} finally {
			turning = null;
		}
	}

	/** From where it lay in the deck to its place, turning over on the way. */
	function arrive(el: HTMLElement, i: number) {
		if (origin?.at !== i || still()) return;
		const from = origin.box;
		origin = null;
		const to = el.getBoundingClientRect();
		const options = { duration: 520, easing: 'cubic-bezier(0.3, 0.7, 0.3, 1)' };
		const x = from.left + from.width / 2 - (to.left + to.width / 2);
		const y = from.top + from.height / 2 - (to.top + to.height / 2);
		el.animate(
			[
				{ transform: `translate(${x}px, ${y}px) scale(${from.width / to.width})` },
				{ transform: 'none' }
			],
			options
		);
		el.firstElementChild?.animate(
			[{ transform: 'rotateY(180deg)' }, { transform: 'none' }],
			options
		);
	}

	function onKey(e: KeyboardEvent) {
		if (!deckEl) return;
		const columns = getComputedStyle(deckEl).gridTemplateColumns.split(' ').length;
		const to = moveInDeck(e.key, at, deck.length, columns);
		if (to === null) return;
		e.preventDefault();
		at = to;
		(deckEl.children[to] as HTMLElement | undefined)?.focus();
	}

	function shuffleAgain() {
		failed = false;
		at = 0;
		onShuffle();
	}

	async function finish(e: Event) {
		if (finishing) return;
		finishing = true;
		failed = false;
		const css = getComputedStyle(e.currentTarget as Element);
		const drawn = drawnThings(kind.layout, deck, taken);
		try {
			const picture = await composeDraw(
				lying.map(({ image, name, reversed, frame }) => ({ src: image, name, reversed, frame })),
				kind.layout.aspect,
				{
					ground: css.getPropertyValue('--r-dark'),
					plain: css.getPropertyValue('--r-raised'),
					ink: css.getPropertyValue('--r-ink')
				}
			);
			if (!gone) onDone(drawn, picture);
		} catch {
			failed = true;
		} finally {
			finishing = false;
		}
	}
</script>

<div
	class="draw"
	style="--frame:{kind.layout.aspect}; --thing:{kind.draw.aspect}; {kind.draw.back_svg
		? `--back:url('${svgDataUrl(kind.draw.back_svg).replaceAll("'", '%27')}')`
		: ''}"
>
	<div class="left">
		<!-- Shown to the eye; what lies where is told in words below. -->
		<div class="table" aria-hidden="true">
			{#each frames as f, i (i)}
				<span
					class="place"
					class:next={i === taken.length}
					class:filled={i < taken.length}
					style="left:{f.x * 100}%; top:{f.y * 100}%; width:{f.w * 100}%; height:{f.h * 100}%"
					>{i + 1}</span
				>
			{/each}
			{#each lying as c (c.at)}
				<span
					class="card"
					style="left:{c.frame.x * 100}%; top:{c.frame.y * 100}%; width:{c.frame.w *
						100}%; height:{c.frame.h * 100}%"
					use:arrive={c.at}
				>
					<span class="turn">
						{#if c.image}
							<img class="front" class:reversed={c.reversed} src={c.image} alt="" />
						{:else}
							<span class="front plain" class:reversed={c.reversed}>{c.name}</span>
						{/if}
						<span class="back behind"></span>
					</span>
				</span>
			{/each}
		</div>

		<div class="told" role="status">
			{#if lying.length && !done}
				<span class="was">{told(lying[lying.length - 1], lying.length - 1)}</span>
			{/if}
			{#if done}
				<strong>{app.kt(kind, 'draw_done', m.reading_draw_done())}</strong>
			{:else}
				<strong>
					{m.reading_draw_next({
						n: taken.length + 1,
						place: app.l(places[taken.length].label, places[taken.length].id)
					})}
				</strong>
			{/if}
		</div>
	</div>

	<div class="right">
		{#if done}
			<ol class="list">
				{#each lying as c, i (c.at)}<li>{told(c, i)}</li>{/each}
			</ol>
			<button class="r-btn r-btn-ink wide" disabled={finishing} onclick={finish} bind:this={doneEl}>
				{app.kt(kind, 'draw_continue', m.reading_draw_continue())}
			</button>
		{:else}
			{#key deck}
				<div class="deck" role="group" aria-label={m.reading_draw_deck()} bind:this={deckEl}>
					{#each deck as face, i (face.entry)}
						<button
							class="slot"
							class:gone={taken.includes(i)}
							class:turning={turning === i}
							tabindex={i === at ? 0 : -1}
							aria-disabled={taken.includes(i)}
							aria-label={app.kt(
								kind,
								'draw_card',
								m.reading_draw_card({ n: i + 1, total: deck.length }),
								{
									n: i + 1,
									total: deck.length
								}
							)}
							onkeydown={onKey}
							onfocus={() => (at = i)}
							onclick={(e) => take(i, e.currentTarget)}
						>
							<span class="back"></span>
						</button>
					{/each}
				</div>
			{/key}
		{/if}
		{#if failed}
			<p class="failed" role="alert">{m.reading_draw_failed()}</p>
		{/if}
		<button class="r-btn-quiet again" disabled={finishing} onclick={shuffleAgain}>
			{app.kt(kind, 'draw_shuffle', m.reading_draw_shuffle())}
		</button>
	</div>
</div>

<style>
	.draw {
		display: grid;
		gap: 0.75rem;
		/* The look of an entry from behind, where the spec has none. */
		--plain-back: repeating-linear-gradient(
			45deg,
			var(--r-accent) 0 3px,
			var(--r-accent-deep) 3px 6px
		);
	}
	.table {
		position: relative;
		width: min(100%, calc(38dvh * var(--frame)));
		aspect-ratio: var(--frame);
		margin: 0 auto;
	}
	.place,
	.card {
		position: absolute;
	}
	.place {
		display: grid;
		place-items: center;
		border: 1.5px dashed var(--r-ink-25);
		border-radius: 6px;
		font: 600 0.875rem var(--r-font-body);
		color: var(--r-ink-45);
		transition:
			border-color 0.2s ease,
			background 0.2s ease;
	}
	.place.next {
		border: 2px solid var(--r-accent);
		background: var(--r-accent-soft);
		color: var(--r-accent-deep);
	}
	/* A laid card covers its outline but for the edges: gone once the card has arrived. */
	.place.filled {
		visibility: hidden;
		transition: visibility 0s 0.5s;
	}
	.card {
		z-index: 2;
		perspective: 60rem;
	}
	.turn {
		position: absolute;
		inset: 0;
		transform-style: preserve-3d;
	}
	.front,
	.behind {
		position: absolute;
		inset: 0;
		width: 100%;
		height: 100%;
		border-radius: 5px;
		backface-visibility: hidden;
	}
	.front {
		display: block;
		object-fit: fill;
		box-shadow: 0 2px 8px color-mix(in srgb, var(--r-ink) 28%, transparent);
	}
	.front.reversed {
		transform: rotate(180deg);
	}
	.front.plain {
		display: grid;
		place-items: center;
		padding: 0.25rem;
		background: var(--r-raised);
		font: 600 0.6875rem var(--r-font-body);
		text-align: center;
	}
	.behind {
		transform: rotateY(180deg);
	}
	.back {
		display: block;
		border-radius: 5px;
		background: var(--back, var(--plain-back)) center / 100% 100% no-repeat;
	}

	/* Two lines, whether there is something to tell on both or not: the deck below must not
	   move while someone reaches for it. */
	.told {
		display: flex;
		flex-direction: column;
		justify-content: flex-end;
		min-height: 2.625rem;
		margin-top: 0.625rem;
		text-align: center;
		line-height: 1.3;
	}
	.told .was {
		font-size: 0.8125rem;
		color: var(--r-ink-60);
	}
	.told strong {
		font-size: 0.9375rem;
	}

	/* The deck: every card but the last of a row is covered by its neighbour, and every row by
	   the next. A button is the strip that is left to see, so what is touched is what is seen. */
	.deck {
		--w: 3rem;
		--strip: 2.375rem;
		--h: calc(var(--w) / var(--thing));
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(1.625rem, 1fr));
		grid-auto-rows: var(--strip);
		padding: 0 calc(var(--w) - 1.625rem) calc(var(--h) - var(--strip)) 0;
		animation: r-deal 0.35s ease;
	}
	.slot {
		position: relative;
		min-width: 0;
		padding: 0;
		border: none;
		background: none;
		cursor: pointer;
		touch-action: manipulation;
	}
	.slot .back {
		position: absolute;
		left: 0;
		top: 0;
		width: var(--w);
		height: var(--h);
		pointer-events: none;
		box-shadow: -1px 0 4px color-mix(in srgb, var(--r-ink) 35%, transparent);
		transition:
			transform 0.14s ease,
			opacity 0.2s ease;
	}
	.slot.gone {
		cursor: default;
	}
	.slot.gone .back {
		opacity: 0;
	}
	@media (hover: hover) {
		.slot:hover:not(.gone) .back {
			transform: translateY(-0.5rem);
		}
	}
	.slot.turning .back {
		transform: translateY(-0.75rem);
	}
	.slot:focus-visible {
		outline: none;
	}
	.slot:focus-visible .back {
		z-index: 1;
		outline: 3px solid var(--r-accent);
		outline-offset: 1px;
	}
	/* A gap keeps its place in the order, and shows that it has the focus. */
	.slot.gone:focus-visible .back {
		opacity: 0.35;
	}
	@keyframes r-deal {
		from {
			opacity: 0;
			transform: translateY(0.75rem);
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.deck {
			animation: none;
		}
		.slot .back {
			transition: none;
		}
	}

	.list {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		gap: 0.375rem;
		font-size: 0.875rem;
		line-height: 1.4;
	}
	.list li {
		padding: 0.5rem 0.875rem;
		border-radius: var(--r-radius-tile);
		background: var(--r-accent-soft);
		color: var(--r-accent-deep);
	}
	.wide {
		width: 100%;
		margin-top: 1rem;
	}
	.again {
		display: block;
		margin: 0.375rem auto 0;
	}
	.failed {
		margin: 0.75rem 0 0;
		text-align: center;
		font-size: 0.8125rem;
		color: var(--r-accent-deep);
	}

	@media (min-width: 900px) {
		.draw {
			grid-template-columns: minmax(0, 5fr) minmax(0, 6fr);
			gap: 2.5rem;
			align-items: center;
		}
		.table {
			width: min(100%, calc(58dvh * var(--frame)));
		}
		.deck {
			--w: 4.25rem;
			--strip: 4.5rem;
			grid-template-columns: repeat(auto-fill, minmax(2.125rem, 1fr));
			padding-right: calc(var(--w) - 2.125rem);
		}
	}
</style>
