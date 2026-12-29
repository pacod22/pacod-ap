<script lang="ts">
	// The reading app's language switcher.
	//
	// Deliberately NOT the app's `layout/LanguageSwitcher.svelte`: that one is
	// painted with the admin design tokens (--color-surface-2, --color-brand),
	// which follow the global light/dark toggle the reading app opts out of — it
	// would render admin chrome on the agent's own look. Same behaviour, the
	// reading app's clothes.
	//
	// It carries its own ground (--r-raised on --r-ink) rather than adapting to
	// the surface underneath, because the reading screens alternate dark and light
	// surfaces and a fixed chip cannot know which one it is sitting on.
	import { page } from '$app/state';
	import { getLocale, setLocale, type Locale } from '#lib/paraglide/runtime.js';
	import { m } from '#lib/paraglide/messages.js';
	import { onlyEnabled } from '#lib/i18n/enabled-locales.ts';
	import { useReadingApp } from '#lib/features/readings/context.ts';
	import LanguageFlag from './LanguageFlag.svelte';

	// Native language names — conventional in a language switcher, so not translated.
	const LOCALES: { code: Locale; label: string }[] = [
		{ code: 'en', label: 'English' },
		{ code: 'bg', label: 'Български' },
		{ code: 'de', label: 'Deutsch' },
		{ code: 'ru', label: 'Русский' }
	];

	const app = useReadingApp();

	// The locales this deployment enables (root layout load, ENABLED_LOCALES),
	// narrowed to the agent's reading languages when its spec lists some of them
	// (a reading comes back in the language it was asked in).
	let offered = $derived.by(() => {
		const enabled = onlyEnabled(LOCALES, page.data.enabledLocales);
		const spoken = app.spec?.languages ?? [];
		const both = enabled.filter((l) => spoken.includes(l.code));
		return both.length ? both : enabled;
	});
	let current = $derived(getLocale());
	let open = $state(false);
	let rootEl = $state<HTMLDivElement | null>(null);

	function pick(code: Locale) {
		open = false;
		// Paraglide writes the PARAGLIDE_LOCALE cookie and reloads, so the server
		// re-renders every string in the new language (no flash of the old one).
		if (code !== current) setLocale(code);
	}

	function onWindowClick(e: MouseEvent) {
		if (open && rootEl && !rootEl.contains(e.target as Node)) open = false;
	}
	function onWindowKeydown(e: KeyboardEvent) {
		if (e.key === 'Escape') open = false;
	}
</script>

<svelte:window onclick={onWindowClick} onkeydown={onWindowKeydown} />

<!-- One language on offer: nothing to switch. -->
{#if offered.length > 1}
	<div class="lang" bind:this={rootEl}>
		<button
			class="chip"
			onclick={() => (open = !open)}
			aria-haspopup="menu"
			aria-expanded={open}
			aria-label={m.language_switch()}
			title={m.language_switch()}
		>
			<LanguageFlag code={current} />
			<span class="code">{current.toUpperCase()}</span>
		</button>

		{#if open}
			<div role="menu" aria-label={m.language_switch()} class="menu">
				{#each offered as loc (loc.code)}
					<button
						role="menuitemradio"
						aria-checked={loc.code === current}
						class="item"
						class:on={loc.code === current}
						onclick={() => pick(loc.code)}
					>
						<LanguageFlag code={loc.code} />
						<span class="label">{loc.label}</span>
						{#if loc.code === current}<span class="tick" aria-hidden="true">✓</span>{/if}
					</button>
				{/each}
			</div>
		{/if}
	</div>
{/if}

<style>
	/* Below the cookie banner (200) and the cropper (300) — it is chrome, not a
	   dialog, and must never sit over either. */
	.lang {
		position: fixed;
		top: 0.75rem;
		right: 0.75rem;
		z-index: 20;
	}

	.chip {
		display: flex;
		align-items: center;
		gap: 0.375rem;
		padding: 0.3125rem 0.5rem;
		border-radius: 999px;
		border: 1px solid var(--r-ink-12);
		background: var(--r-raised);
		box-shadow: var(--r-shadow);
		color: var(--r-ink);
		font: 600 0.625rem var(--r-font-body);
		letter-spacing: 0.06em;
		cursor: pointer;
		transition: border-color 0.15s ease;
	}
	.chip:hover {
		border-color: var(--r-accent);
	}

	.menu {
		position: absolute;
		top: calc(100% + 0.375rem);
		right: 0;
		width: 10rem;
		overflow: hidden;
		padding: 0.25rem 0;
		border-radius: var(--r-radius-tile);
		border: 1px solid var(--r-ink-12);
		background: var(--r-raised);
		box-shadow: 0 6px 20px color-mix(in srgb, var(--r-ink) 18%, transparent);
	}
	.item {
		display: flex;
		width: 100%;
		align-items: center;
		gap: 0.5rem;
		padding: 0.4375rem 0.625rem;
		border: none;
		background: none;
		text-align: left;
		color: var(--r-ink);
		font: 500 0.75rem var(--r-font-body);
		cursor: pointer;
	}
	.item:hover {
		background: var(--r-accent-soft);
	}
	.item.on {
		color: var(--r-accent-deep);
		font-weight: 600;
	}
	.label {
		flex: 1;
	}
	.tick {
		font-size: 0.6875rem;
	}
</style>
