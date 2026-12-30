<script lang="ts">
	// One of the agent's libraries: every entry by group, with a search by name. Reading it
	// costs nothing.
	import { page } from '$app/state';
	import { m } from '#lib/paraglide/messages.js';
	import {
		libraryHref,
		searchEntries,
		type LibraryEntryHead
	} from '#lib/features/readings/index.ts';
	import { useReadingApp } from '#lib/features/readings/context.ts';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	const app = useReadingApp();

	const library = $derived(data.info.library);
	const title = $derived(app.l(library.label, library.id));
	let query = $state('');
	const found = $derived(searchEntries(data.info.entries, query));
	// The groups in the spec's order; entries of none of them come last, without a heading.
	const groups = $derived.by(() => {
		const known = new Set(library.groups.map((g) => g.id));
		const rest = { id: '', label: {}, entries: found.filter((e) => !known.has(e.group ?? '')) };
		return [
			...library.groups.map((g) => ({ ...g, entries: found.filter((e) => e.group === g.id) })),
			rest
		].filter((g) => g.entries.length);
	});
	// Named only when the link named it: the visitor may have another agent as well.
	const named = $derived(page.url.searchParams.get('agent'));
	const href = (e: LibraryEntryHead) =>
		libraryHref(library.id, e.id, named ? data.agent?.id : null, data.variant);
</script>

<svelte:head>
	<title>{title} · {app.t('brand', m.reading_brand())}</title>
</svelte:head>

<main class="r-shell r-shell-wide">
	<header class="head">
		<a class="back" href="/read" aria-label={m.reading_back()}>←</a>
		<div>
			<h1 class="r-display title">{title}</h1>
			{#if app.l(library.intro)}<p class="intro">{app.l(library.intro)}</p>{/if}
		</div>
	</header>

	<input
		class="r-input search"
		type="search"
		bind:value={query}
		placeholder={m.reading_library_search()}
		aria-label={m.reading_library_search()}
	/>

	{#each groups as group (group.id)}
		<section>
			{#if app.l(group.label)}<h2 class="r-eyebrow">{app.l(group.label)}</h2>{/if}
			<ul class="grid">
				{#each group.entries as e (e.id)}
					<li>
						<a href={href(e)}>
							{#if e.image}<img src={e.image} alt="" loading="lazy" />{/if}
							<span>{app.l(e.name, e.id)}</span>
						</a>
					</li>
				{/each}
			</ul>
		</section>
	{:else}
		<p class="none" role="status">{m.reading_library_none()}</p>
	{/each}
</main>

<style>
	.head {
		display: flex;
		align-items: flex-start;
		gap: 0.75rem;
		/* Clears the layout's fixed language chip in the corner. */
		padding: 0.5rem 4.75rem 1rem 0;
	}
	.back {
		text-decoration: none;
		color: var(--r-ink);
		font-size: 1rem;
		line-height: 1.9;
	}
	.title {
		margin: 0;
		font-size: 1.625rem;
	}
	.intro {
		margin: 0.375rem 0 0;
		max-width: 60ch;
		font-size: 0.875rem;
		line-height: 1.55;
		color: var(--r-ink-60);
	}
	.search {
		max-width: 26rem;
	}
	section {
		margin-top: 1.75rem;
	}
	h2 {
		margin: 0 0 0.75rem;
	}
	.grid {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(6.25rem, 1fr));
		gap: 1rem 0.75rem;
	}
	@media (min-width: 900px) {
		.grid {
			grid-template-columns: repeat(auto-fill, minmax(7.5rem, 1fr));
		}
	}
	.grid a {
		display: flex;
		flex-direction: column;
		gap: 0.375rem;
		text-align: center;
		text-decoration: none;
		font-size: 0.75rem;
		line-height: 1.3;
		color: var(--r-ink);
	}
	.grid img {
		display: block;
		width: 100%;
		height: auto;
		border-radius: 8px;
		box-shadow: var(--r-shadow);
		transition: transform 0.15s ease;
	}
	.grid a:hover img {
		transform: translateY(-3px);
	}
	.none {
		margin: 2rem 0;
		font-size: 0.875rem;
		color: var(--r-ink-60);
	}
</style>
