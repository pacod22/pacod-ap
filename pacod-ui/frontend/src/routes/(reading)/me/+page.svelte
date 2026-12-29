<script lang="ts">
	// The reading app's account page, built from the `.r-row` settings rows.
	//
	// What is NOT here is the point: no agent list, no profile picker, no
	// newsletter section, no roles or user id. The reading app knows one agent,
	// and the visitor never learns there are others.
	import { SIGN_OUT_PATH } from '#lib/auth-links.ts';
	import { getLocale, setLocale, type Locale } from '#lib/paraglide/runtime.js';
	import { m } from '#lib/paraglide/messages.js';
	import LanguageFlag from '#lib/components/reading/LanguageFlag.svelte';
	import { page } from '$app/state';
	import { userLabel, userInitial } from '#lib/types/auth.ts';
	import { useReadingApp } from '#lib/features/readings/context.ts';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	const app = useReadingApp();

	const creditsLeft = $derived(data.quota?.request_enabled ? data.quota.request_remaining : null);

	// Native language names — conventional in a language picker, so not translated.
	const ALL_LOCALES: { code: Locale; label: string }[] = [
		{ code: 'en', label: 'English' },
		{ code: 'bg', label: 'Български' },
		{ code: 'de', label: 'Deutsch' },
		{ code: 'ru', label: 'Русский' }
	];
	// The languages this deployment offers (ENABLED_LOCALES, the root layout's).
	const enabled = $derived((page.data.enabledLocales as Locale[] | undefined) ?? []);
	const LOCALES = $derived(
		enabled.length ? ALL_LOCALES.filter((l) => enabled.includes(l.code)) : ALL_LOCALES
	);
	let current = $derived(getLocale());

	function pick(code: Locale) {
		// Same mechanism as the floating chip: Paraglide writes the
		// PARAGLIDE_LOCALE cookie and reloads, so the server re-renders every
		// string in the new language with no flash of the old one.
		if (code !== current) setLocale(code);
	}
</script>

<svelte:head><title>{m.reading_tab_me()} · {app.t('brand', m.reading_brand())}</title></svelte:head>

<main class="r-shell">
	<header class="top">
		<a class="back" href="/read" aria-label={m.reading_auth_back_to_door()}>←</a>
		<h1 class="r-display title">{m.reading_tab_me()}</h1>
	</header>

	<!-- Identity -->
	<section class="who r-card">
		<div class="initial" aria-hidden="true">{userInitial(data.user)}</div>
		<div class="who-text">
			<div class="name">{userLabel(data.user)}</div>
			<div class="email">{data.user.email ?? '—'}</div>
		</div>
	</section>

	{#if creditsLeft !== null}
		<p class="credits">
			{m.reading_credits_left({ count: creditsLeft, period: data.quota!.request_period })}
		</p>
	{/if}

	<!-- Language -->
	<section class="block">
		<h2 class="r-eyebrow">{m.reading_you_language()}</h2>
		<p class="hint">{m.reading_you_language_sub()}</p>
		<div class="pills" role="group" aria-label={m.language_switch()}>
			{#each LOCALES as loc (loc.code)}
				<button
					type="button"
					class="r-pill"
					class:r-pill-on={loc.code === current}
					aria-pressed={loc.code === current}
					onclick={() => pick(loc.code)}
				>
					<LanguageFlag code={loc.code} size="1rem" />
					{loc.label}
				</button>
			{/each}
		</div>
	</section>

	<!-- Password, devices, linked accounts, deleting the account: pacod-id's own
	     pages (this site's realm). A full page load, not the client router. -->
	<section class="block">
		<h2 class="r-eyebrow">{m.reading_you_security()}</h2>
		<div class="r-row">
			<div>
				<div class="r-row-title">{m.reading_you_security_row()}</div>
				<div class="r-row-sub">{m.reading_you_security_sub()}</div>
			</div>
			<a class="r-btn r-btn-ghost small" href={data.accountUrl} data-sveltekit-reload>
				{m.reading_you_open_account()}
			</a>
		</div>
	</section>

	<!-- Sign out (pacod-id's sign-out; it comes back to this site's root). -->
	<form method="POST" action={SIGN_OUT_PATH} class="out">
		<button type="submit" class="r-btn r-btn-ink full">{m.reading_you_sign_out()}</button>
	</form>

	<nav class="tabs">
		<a class="tab" href="/read">{m.reading_tab_read()}</a>
		<a class="tab" href="/readings">{m.reading_tab_archive()}</a>
		<span class="tab on">{m.reading_tab_me()}</span>
	</nav>
</main>

<style>
	.top {
		display: flex;
		align-items: center;
		gap: 0.75rem;
		/* Clears the fixed language chip until the column stops reaching the edge. */
		padding: 0.5rem 4.75rem 1rem 0;
	}
	@media (min-width: 40rem) {
		.top {
			padding-right: 0;
		}
	}
	.back {
		font-size: 1.125rem;
		color: var(--r-ink-45);
	}
	.back:hover {
		color: var(--r-ink);
	}
	.title {
		margin: 0;
		font-size: 1.375rem;
	}

	.who {
		display: flex;
		align-items: center;
		gap: 0.875rem;
		padding: 1rem;
	}
	.initial {
		width: 3rem;
		height: 3rem;
		flex-shrink: 0;
		display: grid;
		place-items: center;
		border-radius: 999px;
		background: var(--r-accent-soft);
		color: var(--r-accent-deep);
		font-family: var(--r-font-display);
		font-size: 1.25rem;
	}
	.who-text {
		min-width: 0;
	}
	.name {
		font-weight: 600;
		font-size: 0.9375rem;
	}
	.email {
		margin-top: 0.125rem;
		font-size: 0.8125rem;
		color: var(--r-ink-45);
		overflow-wrap: anywhere;
	}

	.credits {
		margin: 0.75rem 0 0;
		text-align: center;
		font-size: 0.75rem;
		color: var(--r-ink-45);
	}

	.block {
		margin-top: 1.75rem;
	}
	.hint {
		margin: 0.375rem 0 0.75rem;
		font-size: 0.8125rem;
		line-height: 1.5;
		color: var(--r-ink-60);
	}

	.pills {
		display: flex;
		flex-wrap: wrap;
		gap: 0.5rem;
	}

	.small {
		min-height: 2.25rem;
		padding: 0 0.875rem;
		font-size: 0.75rem;
	}

	.out {
		margin-top: 2rem;
	}
	.full {
		width: 100%;
	}

	.tabs {
		display: flex;
		justify-content: space-around;
		gap: 0.5rem;
		margin-top: 2rem;
		padding-top: 0.875rem;
		border-top: 1.5px solid var(--r-ink-12);
	}
	.tab {
		font-size: 0.6875rem;
		font-weight: 500;
		color: var(--r-ink-45);
	}
	.tab.on {
		font-weight: 600;
		color: var(--r-accent-deep);
	}
</style>
