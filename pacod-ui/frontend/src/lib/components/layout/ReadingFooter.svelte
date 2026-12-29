<script lang="ts">
	import { page } from '$app/state';
	// The reading app's footer: a centred line at the end of the page, on the
	// reading app's own tokens. The site's legal pages, never the platform's agents;
	// "get the app" when there is an app to get (the layout's `appOffered`).
	import { m } from '#lib/paraglide/messages.js';
	import { getLocale } from '#lib/paraglide/runtime.js';
	import { companyLine, operatorOf } from '#lib/legal/operator.ts';
	import { cookieConsent } from '#lib/stores/cookie-consent.svelte.ts';
	import { useReadingApp } from '#lib/features/readings/context.ts';

	const app = useReadingApp();
	const year = String(new Date().getFullYear());
	const imprint = $derived(companyLine(operatorOf(page.data), getLocale()));
</script>

<footer class="reading-footer">
	<nav aria-label={m.landing_footer_col3()}>
		{#if page.data.appOffered}<a href="/app">{m.reading_footer_app()}</a>{/if}
		<a href="/privacy">{m.landing_footer_privacy()}</a>
		<a href="/terms">{m.landing_footer_terms()}</a>
		<a href="/cookies">{m.landing_footer_cookies()}</a>
		<a href="/contact">{m.landing_footer_contact()}</a>
		<button type="button" onclick={() => cookieConsent.open()}>
			{m.footer_cookie_settings()}
		</button>
	</nav>
	<p>{m.footer_rights({ year, brand: app.t('brand', m.reading_brand()) })} · {imprint}</p>
</footer>

<style>
	.reading-footer {
		padding: 1.5rem 1.25rem 2rem;
		text-align: center;
		font-size: 0.75rem;
		color: var(--r-ink-45);
		border-top: 1px solid var(--r-ink-12);
	}
	.reading-footer nav {
		display: flex;
		flex-wrap: wrap;
		justify-content: center;
		gap: 0.375rem 1rem;
		margin-bottom: 0.5rem;
	}
	.reading-footer a,
	.reading-footer button {
		color: inherit;
		background: none;
		border: 0;
		padding: 0;
		font: inherit;
		cursor: pointer;
		text-decoration: none;
	}
	.reading-footer a:hover,
	.reading-footer button:hover {
		color: var(--r-accent-deep);
	}
	.reading-footer p {
		margin: 0;
	}
</style>
