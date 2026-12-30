<script lang="ts">
	// One entry of the agent's library, on a page of its own.
	import { page } from '$app/state';
	import LibraryEntry from '#lib/components/reading/LibraryEntry.svelte';
	import { libraryHref } from '#lib/features/readings/index.ts';
	import { useReadingApp } from '#lib/features/readings/context.ts';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	const app = useReadingApp();

	const library = $derived(data.found.library);
	const title = $derived(app.l(library.label, library.id));
	const named = $derived(page.url.searchParams.get('agent'));
	const all = $derived(libraryHref(library.id, null, named ? data.agent?.id : null, data.variant));
</script>

<svelte:head>
	<title>{app.l(data.found.entry.name, data.found.entry.id)} · {title}</title>
</svelte:head>

<main class="r-shell">
	<a class="up" href={all}>← {title}</a>
	<LibraryEntry {library} entry={data.found.entry} level={1} />
</main>

<style>
	.up {
		display: inline-block;
		margin: 0.5rem 4.75rem 1.25rem 0;
		font-size: 0.8125rem;
		text-decoration: none;
		color: var(--r-ink-60);
	}
</style>
