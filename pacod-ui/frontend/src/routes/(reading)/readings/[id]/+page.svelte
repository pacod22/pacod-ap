<script lang="ts">
	/**
	 * One finished reading.
	 *
	 * One page, two column layouts: the narrative and its meters on the left, the
	 * annotated photo, audio and sharing on the right. On a phone the right rail
	 * simply falls under the left.
	 *
	 * The share sheet is a disclosure rather than a modal: it is a step in the
	 * same page, and modal-ing it would hide the reading behind the thing the
	 * user is about to publish.
	 */
	import { m } from '#lib/paraglide/messages.js';
	import AnnotatedPhoto from '#lib/components/reading/AnnotatedPhoto.svelte';
	import LibraryPanel from '#lib/components/reading/LibraryPanel.svelte';
	import ReadingAudio from '#lib/components/reading/ReadingAudio.svelte';
	import ShareSheet from '#lib/components/reading/ShareSheet.svelte';
	import {
		freshHref,
		photoUrl,
		refusalText,
		rereadHref,
		type Reading,
		type ReadingSymbol
	} from '#lib/features/readings/index.ts';
	import { useReadingApp } from '#lib/features/readings/context.ts';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	const app = useReadingApp();

	// The reading itself follows the loaded data (SvelteKit reuses this component
	// when navigating between two readings). Only the share slug is locally
	// mutable — the sheet mints and revokes it — so it is held as an override
	// that resets whenever a different reading arrives.
	let reading = $derived(data.reading as Reading);
	let slugOverride = $state<string | null | undefined>(undefined);
	let shareSlug = $derived(slugOverride === undefined ? reading.share_slug : slugOverride);

	let sharing = $state(false);
	let ambient = $state(false);
	/** The symbol whose entry is open beside the reading. */
	let openEntry = $state<number | null>(null);

	$effect(() => {
		void reading.id; // a different reading → drop the local overrides
		slugOverride = undefined;
		sharing = false;
		ambient = false;
		openEntry = null;
	});

	let result = $derived(reading.result);
	// The agent's themes: their labels and colours (a theme the spec no longer
	// names shows its key, in the accent colour).
	const themes = $derived(Object.fromEntries((app.spec?.themes ?? []).map((t) => [t.key, t])));
	const themeLabel = (key: string) => app.l(themes[key]?.label, key);
	const themeColor = (key: string) => themes[key]?.color || 'var(--r-accent)';
	const kind = $derived(app.kind(reading.kind));
	// The symbols that are entries of the kind's library, in the order of its places.
	const places = $derived(kind?.layout?.positions ?? []);
	const placeOf = (s: ReadingSymbol) => app.l(places.find((p) => p.id === s.position)?.label);
	/** The number its place has in the instructions; 0 for a symbol without one. */
	const numberOf = (s: ReadingSymbol) => places.findIndex((p) => p.id === s.position) + 1;
	const symbols = $derived.by(() => {
		const at = (s: ReadingSymbol) => numberOf(s) || places.length + 1;
		return [...(result?.symbols ?? [])].sort((a, b) => at(a) - at(b));
	});
	const entries = $derived(kind?.library ? symbols.filter((s) => s.entry) : []);
	const refusal = $derived(reading.refusal);
	let spoken = $derived(
		[result?.title, ...(result?.narrative ?? []), result?.closing_line].filter(Boolean).join('. ')
	);
	let hasPhoto = $derived(reading.photos.length > 0);
	// Drawn on the screen: the photo is a picture of the draw, and is not called a photo.
	const ofDraw = $derived(!!reading.drawn);
	const one = $derived(reading.photos.length === 1);
	// Where this reading's own photos are read once more; null hides the button.
	const again = $derived(
		rereadHref(reading, { agents: data.agents, agent: data.agent, spec: app.spec })
	);
	let takenOn = $derived(
		new Date(reading.created_at).toLocaleDateString(app.locale, {
			day: 'numeric',
			month: 'long'
		})
	);
</script>

<svelte:head>
	<title>{reading.title ?? app.t('brand', m.reading_brand())}</title>
</svelte:head>

<main class="r-shell r-shell-wide" class:beside={openEntry !== null}>
	<header class="top">
		<a class="back" href="/read">←</a>
		<p class="r-eyebrow">
			{app.l(kind?.label, reading.kind)} · {takenOn}
		</p>
		<a class="back" href="/readings" aria-label={m.reading_tab_archive()}>⋯</a>
	</header>

	{#if reading.status !== 'ready' || !result}
		<section class="r-card empty">
			{#if refusal}
				<p class="r-display">{app.kt(kind, 'refused_title', m.reading_refused_title())}</p>
				<p class="empty-sub">
					{refusalText(kind, refusal.reason, app.locale, m.reading_refused_sub())}
				</p>
				{#if refusal.detail}
					<p class="empty-sub">{refusal.detail}</p>
				{/if}
			{:else}
				<p class="r-display">{m.reading_not_ready_title()}</p>
				<!-- Not `reading.error`: that is the technical cause, for the admin page. -->
				<p class="empty-sub">
					{reading.status === 'failed'
						? m.reading_error_generic()
						: ofDraw
							? app.kt(kind, 'drawn_unread', m.reading_drawn_unread())
							: m.reading_not_ready_sub()}
				</p>
			{/if}
			{#if refusal && kind}
				<a class="r-btn r-btn-primary" href={freshHref(reading)}>{m.reading_another_photo()}</a>
			{:else if again}
				<a class="r-btn r-btn-primary" href={again}>
					{ofDraw
						? app.kt(kind, 'drawn_read', m.reading_drawn_read())
						: app.t('read_photos', one ? m.reading_read_photo() : m.reading_read_photos())}
				</a>
			{/if}
			<a class="r-btn {again || (refusal && kind) ? 'r-btn-ghost' : 'r-btn-primary'}" href="/read">
				{m.reading_try_again()}
			</a>
		</section>
	{:else}
		<div class="r-two-pane">
			<!-- ============ Left: the reading ============ -->
			<section class="r-rise">
				<h1 class="r-display headline">{result.title}</h1>

				<div class="prose">
					{#each result.narrative as para, i (i)}
						<p>{para}</p>
					{/each}
				</div>

				{#if result.themes.length}
					<section class="block">
						<h2 class="r-eyebrow">{app.t('themes_heading', m.reading_themes_heading())}</h2>
						<div class="meters">
							{#each result.themes as theme (theme.key)}
								<div class="meter">
									<span class="meter-name">{themeLabel(theme.key)}</span>
									<div
										class="meter-track"
										style="--meter: {themeColor(theme.key)}"
										role="meter"
										aria-valuenow={Math.round(theme.score * 100)}
										aria-valuemin="0"
										aria-valuemax="100"
										aria-label={themeLabel(theme.key)}
									>
										<div class="meter-fill" style="width:{theme.score * 100}%"></div>
									</div>
								</div>
								{#if theme.line}<p class="meter-line">{theme.line}</p>{/if}
							{/each}
						</div>
					</section>
				{/if}

				{#if result.timeline.length}
					<section class="block">
						<h2 class="r-eyebrow">{m.reading_when()}</h2>
						<ol class="timeline">
							{#each result.timeline as point, i (i)}
								<li>
									<span class="node" class:first={i === 0}></span>
									<strong>{point.when}</strong>
									<span>{point.label}</span>
								</li>
							{/each}
						</ol>
					</section>
				{/if}

				{#if result.closing_line}
					<blockquote class="closing r-display">“{result.closing_line}”</blockquote>
				{/if}
			</section>

			<!-- ============ Right: the artefact ============ -->
			<aside class="rail r-rise">
				{#if hasPhoto}
					<AnnotatedPhoto
						src={photoUrl(reading.id, 0)}
						alt={ofDraw
							? app.kt(kind, 'drawn_alt', m.reading_drawn_alt())
							: m.reading_annotated_alt()}
						{symbols}
						photoIndex={0}
						place={placeOf}
						number={numberOf}
						onOpen={kind?.library ? (s) => (openEntry = entries.indexOf(s)) : undefined}
					/>
					{#if entries.length}
						<p class="hint">{app.kt(kind, 'library_hint', m.reading_library_hint())}</p>
					{/if}
				{/if}

				<div class="audio-block">
					<ReadingAudio
						readingId={reading.id}
						text={spoken}
						language={reading.language}
						{ambient}
					/>
					<button class="r-btn-quiet" onclick={() => (ambient = !ambient)}>
						{ambient ? m.reading_audio_compact() : m.reading_audio_ambient()}
					</button>
				</div>

				{#if sharing}
					<ShareSheet
						readingId={reading.id}
						fileName={`${app.t('share_file_name', m.reading_share_file_name())}-${reading.id.slice(0, 8)}.png`}
						title={result.title}
						line={result.closing_line || result.narrative[0] || ''}
						{shareSlug}
						{hasPhoto}
						{ofDraw}
						onSlugChange={(slug) => (slugOverride = slug)}
					/>
				{:else}
					<div class="keep">
						<button class="r-btn r-btn-primary" onclick={() => (sharing = true)}>
							{m.reading_keep_or_pass()}
						</button>
						{#if again}
							<a class="r-btn r-btn-ghost" href={again}>
								{ofDraw
									? app.kt(kind, 'drawn_again', m.reading_drawn_again())
									: app.t('read_again', one ? m.reading_read_again_one() : m.reading_read_again())}
							</a>
						{/if}
						<a class="r-btn r-btn-ghost" href="/read">{m.reading_another_reading()}</a>
					</div>
				{/if}
			</aside>
		</div>
	{/if}
</main>

{#if openEntry !== null && entries[openEntry] && kind?.library}
	<LibraryPanel
		library={kind.library}
		profileId={reading.profile_id}
		variant={data.variant}
		symbols={entries}
		index={openEntry}
		place={placeOf}
		number={numberOf}
		onSelect={(i) => (openEntry = i)}
		onClose={() => (openEntry = null)}
	/>
{/if}

<style>
	/* Room to read on: on a phone the sheet covers the end of the page, on a wide screen the
	   panel covers its right edge. */
	.beside {
		padding-bottom: 72dvh;
	}
	@media (min-width: 900px) {
		.beside {
			padding-bottom: 2rem;
		}
	}
	.hint {
		margin: -0.375rem 0 0;
		font-size: 0.75rem;
		color: var(--r-ink-45);
	}
	.top {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 0.75rem;
		/* The right padding clears the layout's fixed language chip, which sits in
		   the viewport's top-right corner and would otherwise cover the ⋯ link. */
		padding: 0.5rem 4.75rem 1rem 0;
	}
	/* Once the viewport is wider than the content column (68rem) plus that
	   clearance on both sides, the chip is outside the column already and the
	   padding would only drag ⋯ inward for nothing. */
	@media (min-width: 78rem) {
		.top {
			padding-right: 0;
		}
	}
	.back {
		text-decoration: none;
		color: var(--r-ink);
		font-size: 1rem;
		line-height: 1;
	}

	.headline {
		margin: 0 0 1rem;
		font-size: 1.75rem;
	}
	@media (min-width: 900px) {
		.headline {
			font-size: 2.125rem;
			max-width: 24ch;
		}
	}
	.prose p {
		margin: 0 0 0.75rem;
		font-size: 0.9375rem;
		line-height: 1.65;
		color: color-mix(in srgb, var(--r-ink) 82%, transparent);
	}

	.block {
		margin-top: 1.5rem;
	}
	.block h2 {
		margin: 0 0 0.75rem;
	}

	.meters {
		display: flex;
		flex-direction: column;
		gap: 0.5rem;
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
		transition: width 0.6s ease;
	}
	.meter-line {
		margin: 0 0 0.5rem 5.125rem;
		font-size: 0.71875rem;
		line-height: 1.45;
		color: var(--r-ink-60);
	}

	.timeline {
		list-style: none;
		margin: 0;
		padding: 0 0 0 0.875rem;
		border-left: 2px solid var(--r-ink-12);
		display: flex;
		flex-direction: column;
		gap: 0.875rem;
	}
	.timeline li {
		position: relative;
		display: flex;
		flex-direction: column;
	}
	.node {
		position: absolute;
		left: -1.3125rem;
		top: 0.25rem;
		width: 0.75rem;
		height: 0.75rem;
		border-radius: 999px;
		border: 2px dashed color-mix(in srgb, var(--r-ink) 45%, transparent);
	}
	.node.first {
		background: var(--r-accent);
		border: none;
	}
	.timeline strong {
		font-size: 0.71875rem;
	}
	.timeline span:not(.node) {
		font-size: 0.71875rem;
		color: var(--r-ink-60);
	}

	.closing {
		margin: 1.5rem 0 0;
		padding: 0.875rem 1rem;
		border-left: 3px solid var(--r-accent);
		background: var(--r-accent-soft);
		border-radius: 0 14px 14px 0;
		font-size: 1.0625rem;
		line-height: 1.35;
	}

	.rail {
		display: flex;
		flex-direction: column;
		gap: 1rem;
		margin-top: 1.75rem;
	}
	@media (min-width: 900px) {
		.rail {
			margin-top: 0;
		}
	}
	.audio-block {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 0.25rem;
	}
	.audio-block :global(.bar),
	.audio-block :global(.ambient) {
		width: 100%;
	}
	.keep {
		display: flex;
		flex-direction: column;
		gap: 0.5rem;
	}
	.keep .r-btn {
		width: 100%;
	}

	.empty {
		padding: 2rem 1.5rem;
		text-align: center;
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 0.75rem;
	}
	.empty p {
		margin: 0;
	}
	.empty .r-display {
		font-size: 1.25rem;
	}
	.empty-sub {
		font-size: 0.8125rem;
		color: var(--r-ink-60);
	}
</style>
