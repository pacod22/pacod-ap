<script lang="ts">
	// The door (signed out) and the chooser (signed in). One route: a signed-out
	// visitor sees the door, a signed-in one the agent's kinds of reading.
	//
	// Three states, not two: being signed in and having a reading agent are
	// separate facts. A signed-in visitor without one gets an explanation rather
	// than the door, whose button would lead in a circle back here.
	import { m } from '#lib/paraglide/messages.js';
	import { getLocale } from '#lib/paraglide/runtime.js';
	import { page } from '$app/state';
	import { signInHref } from '#lib/auth-links.ts';
	import Seo from '#lib/seo/Seo.svelte';
	import { libraryHref, svgDataUrl } from '#lib/features/readings/index.ts';
	import { useReadingApp } from '#lib/features/readings/context.ts';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	const app = useReadingApp();

	const signedIn = $derived(data.signedIn);
	const hasAgent = $derived(!!data.agent);
	const kinds = $derived(app.spec?.kinds ?? []);
	const creditsLeft = $derived(data.quota?.request_enabled ? data.quota.request_remaining : null);
	// An agent-editor test link (`?agent=…&agent_variant=dev`) carries on into the reading.
	const carry = $derived.by(() => {
		const q = new URLSearchParams();
		for (const k of ['agent', 'agent_variant']) {
			const v = page.url.searchParams.get(k);
			if (v) q.set(k, v);
		}
		const s = q.toString();
		return s ? `?${s}` : '';
	});
	const brand = $derived(app.t('brand', m.reading_brand()));
	// The door's emblem: a few words of the persona's, in its hand (none by default).
	const sigil = $derived(app.t('sigil', ''));
</script>

<Seo
	title={brand}
	description={app.t('tagline', m.reading_tagline())}
	canonicalPath="/read"
	rawTitle
	ogImageAlt={brand}
/>

{#if !signedIn}
	<main class="door r-dark">
		<div class="door-inner r-rise">
			<div class="sigil" aria-hidden="true">
				{#if sigil}<span class="r-hand">{sigil}</span>{/if}
			</div>
			<h1 class="r-display brand">{brand}</h1>
			<p class="tagline">{app.t('tagline', m.reading_tagline())}</p>
			<!-- One button: there is no guest reading (it costs quota and is kept in an
			     account). The issuer's sign-in page offers sign-up itself. -->
			<div class="door-actions">
				<a
					class="r-btn r-btn-primary"
					href={signInHref('/read', { locale: getLocale() })}
					data-sveltekit-reload>{app.t('enter', m.reading_enter())}</a
				>
			</div>
			<p class="footnote">{app.t('account_note', m.reading_account_note())}</p>
		</div>
	</main>
{:else if !hasAgent || !kinds.length}
	<main class="door r-dark">
		<div class="door-inner r-rise">
			<div class="sigil" aria-hidden="true">
				{#if sigil}<span class="r-hand">{sigil}</span>{/if}
			</div>
			<h1 class="r-display brand">
				{hasAgent ? m.reading_not_configured_title() : m.reading_no_agent_title()}
			</h1>
			<p class="tagline">
				{hasAgent ? m.reading_not_configured_body() : m.reading_no_agent_body()}
			</p>
			<div class="door-actions">
				<a class="r-btn r-btn-ghost" href="/me">{m.reading_no_agent_action()}</a>
			</div>
		</div>
	</main>
{:else}
	<!-- More than two kinds do not fit beside each other in the narrow column. -->
	<main class="r-shell" class:r-shell-wide={kinds.length > 2}>
		<header class="head r-rise">
			<p class="r-eyebrow">{app.t('greeting', m.reading_greeting())}</p>
			<h1 class="r-display title">{app.t('choose_title', m.reading_choose_title())}</h1>
		</header>

		<div class="choices">
			{#each kinds as kind (kind.id)}
				<a class="choice r-rise" href={`/read/${kind.id}${carry}`}>
					{#if kind.icon_svg}
						<span class="art" aria-hidden="true"
							><img src={svgDataUrl(kind.icon_svg)} alt="" /></span
						>
					{/if}
					<h2 class="r-display choice-title">{app.l(kind.label, kind.id)}</h2>
					{#if app.l(kind.subtitle)}<p class="choice-sub">{app.l(kind.subtitle)}</p>{/if}
				</a>
			{/each}
		</div>

		{#each app.spec?.libraries ?? [] as library (library.id)}
			<a
				class="r-row library"
				href={libraryHref(
					library.id,
					null,
					page.url.searchParams.has('agent') ? data.agent?.id : null,
					data.variant
				)}
			>
				<span>
					<span class="r-row-title">{app.l(library.label, library.id)}</span>
					{#if app.l(library.intro)}<span class="r-row-sub">{app.l(library.intro)}</span>{/if}
				</span>
				<span aria-hidden="true">›</span>
			</a>
		{/each}

		<nav class="tabs">
			<span class="tab on">{m.reading_tab_read()}</span>
			<a class="tab" href="/readings">{m.reading_tab_archive()}</a>
			<a class="tab" href="/me">{m.reading_tab_me()}</a>
		</nav>

		{#if creditsLeft !== null}
			<p class="credits">
				{m.reading_credits_left({ count: creditsLeft, period: data.quota!.request_period })}
			</p>
		{/if}
	</main>
{/if}

<style>
	/* ---------- The door ---------- */
	.door {
		min-height: 100dvh;
		display: grid;
		place-items: center;
		padding: 2rem 1.75rem;
		text-align: center;
	}
	.door-inner {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 1.375rem;
		max-width: 22rem;
	}
	.sigil {
		width: 7.5rem;
		height: 7.5rem;
		border-radius: 999px;
		border: 1.5px dashed var(--r-accent);
		display: grid;
		place-items: center;
		font-size: 0.8125rem;
		color: var(--r-on-dark-35);
		animation: r-breathe 5s ease-in-out infinite;
	}
	.brand {
		margin: 0;
		font-size: 2.125rem;
		color: var(--r-on-dark);
	}
	.tagline {
		margin: 0;
		white-space: pre-line;
		font-size: 0.8125rem;
		line-height: 1.5;
		color: var(--r-on-dark-60);
	}
	.door-actions {
		width: 100%;
		display: flex;
		flex-direction: column;
		gap: 0.625rem;
		margin-top: 0.5rem;
	}
	.footnote {
		margin: 0;
		font-size: 0.6875rem;
		color: var(--r-on-dark-35);
	}

	/* ---------- The chooser ---------- */
	.head {
		padding-top: 0.75rem;
	}
	.title {
		margin: 0.375rem 0 0;
		font-size: 1.6875rem;
	}
	.choices {
		display: grid;
		gap: 0.875rem;
		margin: 1.25rem 0;
	}
	@media (min-width: 700px) {
		.choices {
			grid-template-columns: repeat(auto-fit, minmax(11rem, 1fr));
		}
	}
	.choice {
		display: flex;
		flex-direction: column;
		gap: 0.5rem;
		padding: 1rem;
		border: 1.5px solid var(--r-ink-16);
		border-radius: var(--r-radius-card);
		text-decoration: none;
		color: inherit;
		transition:
			transform 0.15s ease,
			border-color 0.15s ease;
	}
	.choice:hover {
		transform: translateY(-2px);
		border-color: var(--r-accent);
	}
	.choice {
		background: var(--r-accent-soft);
	}
	.choice:nth-child(even) {
		background: var(--r-ok-soft);
	}
	.art {
		display: block;
		border: 1.5px dashed var(--r-ink-25);
		border-radius: var(--r-radius-tile);
		padding: 0.5rem;
	}
	.art img {
		display: block;
		width: 100%;
		height: 7.5rem;
		object-fit: contain;
	}
	.choice-title {
		margin: 0;
		font-size: 1.1875rem;
	}
	.choice-sub {
		margin: 0;
		font-size: 0.71875rem;
		line-height: 1.4;
		color: var(--r-ink-60);
	}

	.library {
		margin-bottom: 1.25rem;
		text-decoration: none;
		color: inherit;
	}
	.library > span:first-child > span {
		display: block;
	}
	.library:hover {
		border-color: var(--r-accent);
	}
	.tabs {
		display: flex;
		justify-content: space-around;
		padding-top: 0.875rem;
		border-top: 1.5px solid var(--r-ink-12);
	}
	.tab {
		font: 500 0.625rem var(--r-font-body);
		color: var(--r-ink-45);
		text-decoration: none;
	}
	.tab.on {
		font-weight: 600;
		color: var(--r-accent-deep);
	}
	.credits {
		margin: 0.75rem 0 0;
		text-align: center;
		font-size: 0.6875rem;
		color: var(--r-ink-45);
	}
</style>
