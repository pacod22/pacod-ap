<script lang="ts">
	// The reading app's own shell (a reading agent's front end). It shares nothing
	// with AppShell: no sidebar, no admin chrome, no theme toggle. The agent's look
	// (palette and fonts, from its reading spec) is applied here as CSS variables;
	// a page may bring its own look (a shared reading shows its agent's).
	import '#lib/styles/reading.css';
	import type { Snippet } from 'svelte';
	import { page } from '$app/state';
	import { getLocale } from '#lib/paraglide/runtime.js';
	import LanguageChip from '#lib/components/reading/LanguageChip.svelte';
	import ReadingFooter from '#lib/components/layout/ReadingFooter.svelte';
	import { lookStyle, type LookSpec } from '#lib/features/readings/index.ts';
	import { readingApp, setReadingApp } from '#lib/features/readings/context.ts';
	import type { LayoutData } from './$types';

	let { data, children }: { data: LayoutData; children: Snippet } = $props();

	setReadingApp(
		readingApp(
			() => data.info,
			() => getLocale()
		)
	);

	const look = $derived<LookSpec | null>(
		(page.data as { look?: LookSpec | null }).look ?? data.info?.spec?.look ?? null
	);
	const fontsUrl = $derived(look?.fonts?.css_url ?? '');

	// The language chip and the footer are hidden while a reading is being taken:
	// changing the language reloads the page (and a footer link navigates away),
	// while the photos live only as in-memory Blobs in read/[kind], so either would
	// silently throw them away. Every other screen is server-rendered from data, so
	// a reload costs nothing there.
	const showChrome = $derived(!page.url.pathname.startsWith('/read/'));
</script>

<svelte:head>
	{#if fontsUrl}
		<link rel="stylesheet" href={fontsUrl} />
	{/if}
	{#if look?.palette?.['--r-dark']}
		<meta name="theme-color" content={look.palette['--r-dark']} />
	{/if}
</svelte:head>

<div class="reading-app" style={lookStyle(look)}>
	{#if showChrome}
		<LanguageChip />
	{/if}
	{@render children()}
	{#if showChrome}
		<ReadingFooter />
	{/if}
</div>
