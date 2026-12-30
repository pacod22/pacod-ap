<script lang="ts">
	/**
	 * The entries of a reading's symbols, one at a time, beside the reading: a panel at the
	 * right edge on a wide screen, a sheet from below on a phone. Not modal: the reading
	 * stays readable, and scrollable, next to it.
	 */
	import { tick, untrack } from 'svelte';
	import { m } from '#lib/paraglide/messages.js';
	import {
		fetchEntry,
		libraryHref,
		type LibraryEntryInfo,
		type ReadingSymbol
	} from '#lib/features/readings/index.ts';
	import { useReadingApp } from '#lib/features/readings/context.ts';
	import LibraryEntry from './LibraryEntry.svelte';

	interface Props {
		library: string;
		profileId: string;
		variant?: 'prod' | 'dev';
		/** The symbols that are entries of the library, in the order of their numbers. */
		symbols: ReadingSymbol[];
		/** Which one is open. */
		index: number;
		/** The name of the place a symbol lies at. */
		place: (symbol: ReadingSymbol) => string;
		/** The number it has on the photo; 0 for none. */
		number: (symbol: ReadingSymbol) => number;
		onSelect: (index: number) => void;
		onClose: () => void;
	}
	let {
		library,
		profileId,
		variant = 'prod',
		symbols,
		index,
		place,
		number,
		onSelect,
		onClose
	}: Props = $props();

	const app = useReadingApp();
	const symbol = $derived(symbols[index]);
	const entryId = $derived(symbol?.entry ?? '');

	let info = $state.raw<LibraryEntryInfo | null>(null);
	let failed = $state(false);
	let attempt = $state(0);
	let body = $state<HTMLElement | null>(null);
	let panel = $state<HTMLElement | null>(null);

	// Entries already opened are kept: going back and forth between them asks once.
	const seen = new Map<string, LibraryEntryInfo>();

	$effect(() => {
		void attempt;
		const id = entryId;
		if (!id) return;
		failed = false;
		body?.scrollTo({ top: 0 });
		info = seen.get(id) ?? null;
		if (info) return;
		const abort = new AbortController();
		fetchEntry(library, id, { profileId, variant }, abort.signal).then(
			(found) => {
				seen.set(id, found);
				if (!abort.signal.aborted) info = found;
			},
			() => {
				if (!abort.signal.aborted) failed = true;
			}
		);
		return () => abort.abort();
	});

	// Focus follows into the panel, and goes back to what opened it.
	$effect(() => {
		const opener = document.activeElement as HTMLElement | null;
		void tick().then(() => untrack(() => panel)?.focus({ preventScroll: true }));
		return () => opener?.focus?.({ preventScroll: true });
	});
</script>

<svelte:window onkeydown={(e) => e.key === 'Escape' && onClose()} />

<div class="panel" role="dialog" tabindex="-1" aria-label={symbol?.name ?? ''} bind:this={panel}>
	<header class="bar">
		{#if symbols.length > 1}
			<nav class="pick">
				{#each symbols as s, i (i)}
					<button
						class="n"
						class:on={i === index}
						aria-pressed={i === index}
						aria-label={[place(s), s.name].filter(Boolean).join(': ')}
						title={s.name}
						onclick={() => onSelect(i)}>{number(s) || i + 1}</button
					>
				{/each}
			</nav>
		{/if}
		<button class="close" onclick={onClose} aria-label={m.reading_library_close()}>✕</button>
	</header>

	<div class="body" bind:this={body}>
		{#if info && info.entry.id === entryId}
			<LibraryEntry
				library={info.library}
				entry={info.entry}
				reversed={symbol.reversed ?? null}
				place={place(symbol)}
				said={symbol.meaning}
			/>
			<a class="r-btn r-btn-ghost all" href={libraryHref(library, null, profileId, variant)}>
				{app.l(info.library.label, m.reading_library_all())}
			</a>
		{:else if failed}
			<p class="note" role="alert">{m.reading_library_failed()}</p>
			<button class="r-btn r-btn-ghost all" onclick={() => (attempt += 1)}>
				{m.reading_photos_retry()}
			</button>
		{:else}
			<p class="note" role="status">{m.reading_library_loading()}</p>
		{/if}
	</div>
</div>

<style>
	/* A sheet from below; the reading above it can still be scrolled. */
	.panel {
		position: fixed;
		inset: auto 0 0;
		z-index: 60;
		display: flex;
		flex-direction: column;
		max-height: 72dvh;
		border-radius: 24px 24px 0 0;
		border: 1px solid var(--r-ink-12);
		background: var(--r-raised);
		box-shadow: 0 -8px 32px color-mix(in srgb, var(--r-ink) 22%, transparent);
		animation: rise 0.22s ease;
	}
	.panel:focus {
		outline: none;
	}
	@media (min-width: 900px) {
		.panel {
			inset: 0 0 0 auto;
			width: 25rem;
			max-height: none;
			border-radius: 24px 0 0 24px;
			animation-name: slide;
		}
	}
	@keyframes rise {
		from {
			transform: translateY(2rem);
			opacity: 0;
		}
	}
	@keyframes slide {
		from {
			transform: translateX(2rem);
			opacity: 0;
		}
	}
	.bar {
		flex: none;
		display: flex;
		align-items: center;
		gap: 0.5rem;
		padding: 0.75rem 0.875rem 0.625rem 1.25rem;
		border-bottom: 1px solid var(--r-ink-12);
	}
	.pick {
		display: flex;
		gap: 0.375rem;
	}
	.n,
	.close {
		width: 2.25rem;
		height: 2.25rem;
		border-radius: 999px;
		border: 1.5px solid var(--r-ink-20);
		background: none;
		color: var(--r-ink);
		font: 600 0.8125rem var(--r-font-body);
		cursor: pointer;
	}
	.n.on {
		border-color: var(--r-accent);
		background: var(--r-accent);
		color: var(--r-on-accent);
	}
	.close {
		margin-left: auto;
		border-color: transparent;
		color: var(--r-ink-60);
	}
	.body {
		overflow-y: auto;
		overscroll-behavior: contain;
		padding: 1.125rem 1.25rem max(1.5rem, env(safe-area-inset-bottom));
	}
	.all {
		width: 100%;
		margin-top: 1.5rem;
		text-decoration: none;
	}
	.note {
		margin: 1rem 0;
		text-align: center;
		font-size: 0.8125rem;
		color: var(--r-ink-60);
	}
</style>
