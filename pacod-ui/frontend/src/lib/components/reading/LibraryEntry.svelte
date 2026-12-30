<script lang="ts">
	/**
	 * One entry of an agent's library: its picture, keywords and sections.
	 *
	 * Opened from a reading, `reversed` says how it lay there: the picture is then shown
	 * that way, and the section for that way comes first, marked. Used by the panel beside a
	 * reading and by the entry's own page.
	 */
	import { m } from '#lib/paraglide/messages.js';
	import {
		entrySections,
		type LibraryEntry,
		type LibrarySpec
	} from '#lib/features/readings/index.ts';
	import { useReadingApp } from '#lib/features/readings/context.ts';

	interface Props {
		library: LibrarySpec;
		entry: LibraryEntry;
		/** How it lay in the reading; null/undefined outside one. */
		reversed?: boolean | null;
		/** Where it lay, and what the reading said of it. */
		place?: string;
		said?: string;
		/** The heading's level: 1 on the entry's own page, 2 beside a reading. */
		level?: 1 | 2;
	}
	let { library, entry, reversed = null, place = '', said = '', level = 2 }: Props = $props();

	const app = useReadingApp();
	const name = $derived(app.l(entry.name, entry.id));
	const group = $derived(library.groups.find((g) => g.id === entry.group));
	const sections = $derived(entrySections(library, entry, reversed));
</script>

<article class="entry">
	<header>
		{#if entry.image}
			<img class="picture" class:turned={reversed === true} src={entry.image} alt={name} />
		{/if}
		<div class="head">
			<p class="r-eyebrow">{place || app.l(group?.label)}</p>
			<svelte:element this={`h${level}`} class="r-display name">{name}</svelte:element>
			{#if reversed}
				<p class="way">{app.t('symbol_reversed', m.reading_symbol_reversed())}</p>
			{/if}
			{#if app.l(entry.keywords)}<p class="keywords">{app.l(entry.keywords)}</p>{/if}
		</div>
	</header>

	{#if said}<p class="said r-display">“{said}”</p>{/if}

	{#each sections as section (section.key)}
		<section class:lay={section.lay}>
			<svelte:element this={`h${level + 1}`} class="section-title">
				{app.l(section.label, section.key)}
				{#if section.lay}
					<span class="lay-tag">{app.t('library_lay', m.reading_library_lay())}</span>
				{/if}
			</svelte:element>
			<p>{app.l(section.text)}</p>
		</section>
	{/each}
</article>

<style>
	header {
		display: flex;
		gap: 1rem;
		align-items: flex-start;
	}
	.picture {
		flex: none;
		width: 7.5rem;
		height: auto;
		border-radius: 8px;
		box-shadow: var(--r-shadow);
	}
	.picture.turned {
		transform: rotate(180deg);
	}
	.head {
		min-width: 0;
	}
	.head p {
		margin: 0;
	}
	.name {
		margin: 0.25rem 0 0;
		font-size: 1.375rem;
		overflow-wrap: anywhere;
	}
	.head .way {
		margin-top: 0.25rem;
		font-size: 0.75rem;
		font-weight: 600;
		color: var(--r-accent-deep);
	}
	.head .keywords {
		margin-top: 0.5rem;
		font-size: 0.8125rem;
		line-height: 1.5;
		color: var(--r-ink-60);
	}
	.said {
		margin: 1rem 0 0;
		font-size: 0.9375rem;
		line-height: 1.45;
	}
	section {
		margin-top: 1.125rem;
	}
	section.lay {
		padding: 0.75rem 0.875rem;
		border-radius: var(--r-radius-tile);
		background: var(--r-accent-soft);
	}
	.section-title {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: 0.5rem;
		margin: 0 0 0.25rem;
		font: 600 0.8125rem var(--r-font-body);
	}
	.lay-tag {
		font-weight: 500;
		font-size: 0.6875rem;
		color: var(--r-accent-deep);
	}
	section p {
		margin: 0;
		font-size: 0.875rem;
		line-height: 1.6;
		color: color-mix(in srgb, var(--r-ink) 82%, transparent);
	}
</style>
