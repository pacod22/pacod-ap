<script lang="ts">
	/**
	 * A shared reading, seen by someone who may have no account (a public link's
	 * destination).
	 *
	 * Reads like the owner's result page but carries less: no photo gallery, no
	 * question, no archive, no delete. It ends with the one thing a visitor is
	 * here to be offered: the chance to have their own reading.
	 */
	import { m } from '#lib/paraglide/messages.js';
	import AnnotatedPhoto from '#lib/components/reading/AnnotatedPhoto.svelte';
	import ReadingAudio from '#lib/components/reading/ReadingAudio.svelte';
	import {
		publicPhotoUrl,
		publicAudioUrl,
		type PublicReading
	} from '#lib/features/readings/index.ts';
	import Seo from '#lib/seo/Seo.svelte';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	let reading = $derived(data.reading as PublicReading);
	let result = $derived(reading.result);
	let spoken = $derived(
		[result?.title, ...(result?.narrative ?? []), result?.closing_line].filter(Boolean).join('. ')
	);
	// The shared reading's agent: its texts, themes and kind label come with the
	// reading (the visitor may have no agent of their own, or another one).
	const t = (key: string, fallback: string) => reading.texts?.[key] || fallback;
	const themes = $derived(Object.fromEntries((reading.themes ?? []).map((th) => [th.key, th])));
	const themeLabel = (key: string) => themes[key]?.label || key;
	const themeColor = (key: string) => themes[key]?.color || 'var(--r-accent)';
	const brand = $derived(t('brand', m.reading_brand()));
</script>

<!--
	A shared reading is a private artefact someone chose to publish, not something
	search engines should index — hence `noindex`. It still
	needs the FULL preview block, because the whole point of the page is being
	pasted into WhatsApp or Messenger: `noindex` keeps it out of results, the OG
	tags make the link render as a card.
-->
<Seo
	title={result?.title ?? brand}
	description={result?.closing_line ?? t('tagline', m.reading_tagline())}
	ogImage={publicPhotoUrl(data.slug)}
	ogImageAlt={result?.title ?? brand}
	ogType="article"
	noindex
	rawTitle
/>

<main class="r-shell">
	<header class="brandline">
		<span class="r-display brand">{brand}</span>
		<span class="r-eyebrow">{reading.kind_label ?? reading.kind}</span>
	</header>

	{#if result}
		<article class="r-rise">
			<AnnotatedPhoto
				src={publicPhotoUrl(data.slug)}
				alt={reading.drawn ? t('drawn_alt', m.reading_drawn_alt()) : m.reading_annotated_alt()}
				symbols={result.symbols}
				photoIndex={0}
			/>

			<h1 class="r-display headline">{result.title}</h1>

			<div class="prose">
				{#each result.narrative as para, i (i)}
					<p>{para}</p>
				{/each}
			</div>

			{#if result.themes.length}
				<div class="meters">
					{#each result.themes as theme (theme.key)}
						<div class="meter">
							<span class="meter-name">{themeLabel(theme.key)}</span>
							<div class="meter-track" style="--meter: {themeColor(theme.key)}">
								<div class="meter-fill" style="width:{theme.score * 100}%"></div>
							</div>
						</div>
					{/each}
				</div>
			{/if}

			{#if reading.has_audio}
				<div class="audio">
					<ReadingAudio src={publicAudioUrl(data.slug)} text={spoken} language={reading.language} />
				</div>
			{/if}

			{#if result.closing_line}
				<blockquote class="closing r-display">“{result.closing_line}”</blockquote>
			{/if}
		</article>
	{/if}

	<section class="invite r-dark">
		<p class="r-display invite-title">{t('invite_title', m.reading_invite_title())}</p>
		<p class="invite-sub">{t('invite_sub', m.reading_invite_sub())}</p>
		<a class="r-btn r-btn-primary" href="/read">{t('invite_cta', m.reading_invite_cta())}</a>
	</section>
</main>

<style>
	.brandline {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		gap: 0.75rem;
		/* Right padding clears the layout's fixed language chip in the corner. */
		padding: 1rem 4.75rem 1rem 0;
	}
	/* Past the content column (30rem) plus that clearance either side, the chip
	   no longer overlaps the column and the padding is pure loss. */
	@media (min-width: 40rem) {
		.brandline {
			padding-right: 0;
		}
	}
	.brand {
		font-size: 1.125rem;
	}
	.headline {
		margin: 1.125rem 0 0.875rem;
		font-size: 1.75rem;
	}
	.prose p {
		margin: 0 0 0.75rem;
		font-size: 0.9375rem;
		line-height: 1.65;
		color: color-mix(in srgb, var(--r-ink) 82%, transparent);
	}
	.meters {
		display: flex;
		flex-direction: column;
		gap: 0.5rem;
		margin: 1.25rem 0;
	}
	.meter {
		display: flex;
		align-items: center;
		gap: 0.625rem;
	}
	.meter-name {
		width: 4.5rem;
		flex: none;
		font: 600 0.71875rem var(--r-font-body);
	}
	.meter-track {
		flex: 1;
		height: 9px;
		border-radius: 99px;
		background: var(--r-ink-12);
		overflow: hidden;
	}
	.meter-fill {
		height: 100%;
		border-radius: 99px;
		background: var(--meter, var(--r-accent));
	}
	.audio {
		margin: 1.25rem 0;
	}
	.closing {
		margin: 1.25rem 0 0;
		padding: 0.875rem 1rem;
		border-left: 3px solid var(--r-accent);
		background: var(--r-accent-soft);
		border-radius: 0 14px 14px 0;
		font-size: 1.0625rem;
		line-height: 1.35;
	}
	.invite {
		margin: 2rem 0 1rem;
		padding: 1.75rem 1.5rem;
		border-radius: 22px;
		text-align: center;
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 0.625rem;
	}
	.invite-title {
		margin: 0;
		font-size: 1.375rem;
		color: var(--r-on-dark);
	}
	.invite-sub {
		margin: 0 0 0.375rem;
		font-size: 0.75rem;
		color: var(--r-on-dark-60);
	}
</style>
