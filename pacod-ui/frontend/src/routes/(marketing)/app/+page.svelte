<script lang="ts">
	// "Get the app" — the Android test build now, the store listings later.
	//
	// Public on purpose: a signed-out visitor sees what is on offer and a sign-in
	// link that returns here; only the APK request itself needs a session (the
	// backend route enforces it). Moving to the stores is a settings change on the
	// admin "App releases" page: store buttons appear as soon as a link is set, and
	// switching the APK off removes the test-build card.
	//
	// Not indexed until a store link exists — a search result for a page whose
	// only offer is a sign-in-gated test build helps nobody. For the same reason it
	// is in no built-in sitemap (a site may list it in site.json `seo.sitemap`).
	//
	// The buttons and the QR code take the site's theme colours (site.json `theme`).
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { getLocale } from '#lib/paraglide/runtime.js';
	import { signInHref as signInLink } from '#lib/auth-links.ts';
	import { m } from '#lib/paraglide/messages.js';
	import Seo from '#lib/seo/Seo.svelte';
	import { androidVersion, formatBytes } from '#lib/features/app-releases/format.ts';
	import { apkDownloadUrl } from '#lib/features/app-releases/public.ts';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	const site = $derived(page.data.site);
	const name = $derived(site.siteName);
	const release = $derived(data.info?.current ?? null);
	const playUrl = $derived(data.info?.play_store_url ?? '');
	const appStoreUrl = $derived(data.info?.app_store_url ?? '');
	const hasStoreLink = $derived(!!(playUrl || appStoreUrl));

	const eyebrow = $derived(data.texts.eyebrow ?? m.app_page_eyebrow({ name }));
	const heading = $derived(data.texts.heading ?? m.app_page_heading());
	const lead = $derived(data.texts.lead ?? m.app_page_lead());
	const description = $derived(data.texts.description ?? m.app_page_description({ name }));

	// Notes in the visitor's language, English as the fallback. Plain text.
	const notes = $derived.by(() => {
		const all = release?.notes ?? {};
		return all[getLocale()] ?? all.en ?? '';
	});
	const requires = $derived.by(() => {
		if (!release?.min_sdk) return null;
		const version = androidVersion(release.min_sdk);
		return version
			? m.app_page_requires({ version })
			: m.app_page_requires_api({ level: release.min_sdk });
	});
	// The site's sign-in, back to this page.
	const signInHref = $derived(signInLink('/app', { locale: getLocale() }));

	// iPhone/iPad (iPadOS reports itself as a Mac with touch). Client-only, so the
	// server render never guesses; the note only ever ADDS information.
	let isIos = $state(false);
	onMount(() => {
		const ua = navigator.userAgent;
		isIos = /iPhone|iPad|iPod/i.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1);
	});

	let copied = $state(false);
	async function copyChecksum() {
		if (!release) return;
		try {
			await navigator.clipboard.writeText(release.sha256);
			copied = true;
			setTimeout(() => (copied = false), 2000);
		} catch {
			/* clipboard blocked — the value is selectable anyway */
		}
	}

	function day(iso: string | null): string {
		if (!iso) return '—';
		const d = new Date(iso);
		return Number.isNaN(d.getTime())
			? '—'
			: d.toLocaleDateString(getLocale(), { dateStyle: 'medium', timeZone: 'UTC' });
	}
</script>

<Seo
	title={m.app_page_title()}
	{description}
	canonicalPath="/app"
	localized={hasStoreLink}
	noindex={!hasStoreLink}
/>

<div
	class="app-page"
	style:--app-accent={site.theme.color}
	style:--app-on-accent={site.theme.background}
>
	<p class="eyebrow">{eyebrow}</p>
	<h1>{heading}</h1>
	<p class="lead">{lead}</p>

	{#if hasStoreLink}
		<div class="stores">
			{#if playUrl}
				<a class="btn" href={playUrl} rel="noopener">{m.app_page_store_play()}</a>
			{/if}
			{#if appStoreUrl}
				<a class="btn" href={appStoreUrl} rel="noopener">{m.app_page_store_apple()}</a>
			{/if}
		</div>
	{/if}

	{#if isIos && !appStoreUrl}
		<p class="note">{m.app_page_ios_soon()}</p>
	{/if}

	<div class="cols">
		{#if release}
			<section class="card apk">
				<h2 class="card-title">{m.app_page_test_title()}</h2>
				<p class="sub">{m.app_page_test_sub()}</p>

				<dl class="facts">
					<div>
						<dt>{m.app_page_version_label()}</dt>
						<dd>{release.version_name}</dd>
					</div>
					<div>
						<dt>{m.app_page_size_label()}</dt>
						<dd>{formatBytes(release.bytes)}</dd>
					</div>
					<div>
						<dt>{m.app_page_released_label()}</dt>
						<dd>{day(release.released_at)}</dd>
					</div>
				</dl>
				{#if requires}<p class="requires">{requires}</p>{/if}

				{#if data.signedIn}
					<a class="btn full" href={apkDownloadUrl(release.id)} download>
						{m.app_page_download()}
					</a>
				{:else}
					<a class="btn full" href={signInHref} data-sveltekit-reload>{m.app_page_sign_in()}</a>
					<p class="hint">{m.app_page_sign_in_sub()}</p>
				{/if}

				{#if notes}
					<h3>{m.app_page_whats_new()}</h3>
					<p class="notes">{notes}</p>
				{/if}

				<h3>{m.app_page_checksum()}</h3>
				<div class="sha">
					<code>{release.sha256}</code>
					<button type="button" class="copy" onclick={copyChecksum}>
						{copied ? m.app_page_copied() : m.app_page_copy()}
					</button>
				</div>

				<details class="install">
					<summary>{m.app_page_install_title()}</summary>
					<ol>
						<li>{m.app_page_install_1()}</li>
						<li>{m.app_page_install_2()}</li>
						<li>{m.app_page_install_3()}</li>
						<li>{m.app_page_install_4()}</li>
					</ol>
				</details>
			</section>
		{:else if !hasStoreLink}
			<section class="card apk empty">
				<p>{m.app_page_unavailable()}</p>
			</section>
		{/if}

		{#if release || hasStoreLink}
			<!-- Desktop only: the visitor is on the wrong device for an APK. -->
			<aside class="card qr">
				<h2 class="card-title">{m.app_page_qr_title()}</h2>
				<div class="qr-code" role="img" aria-label={data.pageUrl}>
					<!-- SVG generated server-side by uqr from our own page URL -->
					<!-- eslint-disable-next-line svelte/no-at-html-tags -->
					{@html data.qrSvg}
				</div>
				<p class="hint">{m.app_page_qr_sub()}</p>
			</aside>
		{/if}
	</div>
</div>

<style>
	/* The heading block matches the info pages' (`.legal` in (marketing)/+layout.svelte);
	   colours are the global --color-* tokens, except the buttons, which are the
	   site's theme colour on its background. */
	.app-page {
		max-width: 56rem;
		margin-inline: auto;
	}
	.eyebrow {
		font-family: var(--font-mono);
		font-size: 0.72rem;
		text-transform: uppercase;
		letter-spacing: 0.14em;
		color: var(--color-brand);
		font-weight: 600;
		margin: 0 0 10px;
	}
	h1 {
		font-family: var(--font-display);
		font-size: clamp(2rem, 4vw, 2.75rem);
		font-weight: 800;
		letter-spacing: -0.03em;
		line-height: 1.08;
		margin: 0 0 12px;
	}
	.lead {
		max-width: 42rem;
		font-size: 1.1rem;
		color: var(--color-text-muted);
		line-height: 1.6;
		margin: 0;
	}
	h3 {
		margin: 1.5rem 0 0.5rem;
		font-size: 0.95rem;
		font-weight: 700;
	}
	.note {
		margin: 1rem 0 0;
		background: var(--color-surface-2);
		border: 1px solid var(--color-border);
		border-radius: var(--r-md, 12px);
		padding: 12px 16px;
		font-size: 0.92rem;
		color: var(--color-text-muted);
	}
	.stores {
		display: flex;
		flex-wrap: wrap;
		gap: 0.75rem;
		margin-top: 1.25rem;
	}
	.cols {
		display: grid;
		gap: 1.25rem;
		margin-top: 1.75rem;
	}
	.card {
		background: var(--color-surface);
		border: 1px solid var(--color-border);
		border-radius: var(--r-md, 12px);
		padding: 1.25rem;
	}
	.card-title {
		margin: 0;
		font-family: var(--font-display);
		font-size: 1.1rem;
		font-weight: 700;
	}
	.sub {
		margin: 0.375rem 0 1rem;
		color: var(--color-text-muted);
		font-size: 0.9rem;
		line-height: 1.5;
	}
	.facts {
		display: grid;
		grid-template-columns: repeat(3, minmax(0, 1fr));
		gap: 0.75rem;
		margin: 0 0 0.75rem;
	}
	.facts dt {
		font-size: 0.72rem;
		color: var(--color-text-faint);
	}
	.facts dd {
		margin: 0.125rem 0 0;
		font-weight: 600;
	}
	.requires {
		margin: 0 0 1rem;
		font-size: 0.85rem;
		color: var(--color-text-muted);
	}
	.btn {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		padding: 0.7rem 1.25rem;
		border-radius: 999px;
		background: var(--app-accent);
		color: var(--app-on-accent);
		font-weight: 600;
		text-decoration: none;
	}
	.btn:hover {
		filter: brightness(1.08);
	}
	.full {
		width: 100%;
	}
	.hint {
		margin: 0.5rem 0 0;
		font-size: 0.78rem;
		color: var(--color-text-faint);
		text-align: center;
	}
	.notes {
		margin: 0;
		white-space: pre-line;
		font-size: 0.92rem;
		line-height: 1.55;
	}
	.sha {
		display: flex;
		align-items: center;
		gap: 0.5rem;
	}
	.sha code {
		flex: 1;
		min-width: 0;
		overflow-wrap: anywhere;
		font-size: 0.72rem;
		line-height: 1.5;
		color: var(--color-text-muted);
		user-select: all;
	}
	.copy {
		flex-shrink: 0;
		padding: 0.25rem 0.5rem;
		border: 1px solid var(--color-border);
		border-radius: 6px;
		background: transparent;
		color: var(--color-text);
		font-size: 0.78rem;
		cursor: pointer;
	}
	.install {
		margin-top: 1.25rem;
		font-size: 0.92rem;
	}
	.install summary {
		cursor: pointer;
		font-weight: 600;
	}
	.install ol {
		margin: 0.75rem 0 0;
		padding-left: 1.25rem;
		line-height: 1.55;
		color: var(--color-text-muted);
	}
	.install li + li {
		margin-top: 0.375rem;
	}
	.empty p {
		margin: 0;
		color: var(--color-text-muted);
	}

	/* The QR code only makes sense on a computer: on the phone the visitor
	   already is where the APK goes. */
	.qr {
		display: none;
	}
	@media (min-width: 900px) {
		.cols {
			grid-template-columns: minmax(0, 1fr) 16rem;
			align-items: start;
		}
		.qr {
			display: block;
			text-align: center;
		}
		.qr-code {
			margin: 0.75rem auto 0;
			width: 12rem;
		}
		.qr-code :global(svg) {
			display: block;
			width: 100%;
			height: auto;
			border-radius: 8px;
		}
	}
</style>
