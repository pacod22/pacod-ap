<script lang="ts">
	// One inline flag, drawn not fetched — CSP-safe, no asset to ship, and it
	// renders identically on the dark and light surfaces.
	//
	// Shared by the floating LanguageChip and the language row on /me, so
	// the four SVGs exist once. `size` scales both axes; the 3:2 ratio is fixed
	// by the viewBox.
	import type { Locale } from '#lib/paraglide/runtime.js';

	let { code, size = '1.125rem' }: { code: Locale; size?: string } = $props();
</script>

{#if code === 'en'}
	<!-- United Kingdom (Union Jack, simplified) -->
	<svg viewBox="0 0 24 16" class="flag" style="width: {size}" aria-hidden="true">
		<rect width="24" height="16" fill="#012169" />
		<path d="M0 0l24 16M24 0L0 16" stroke="#fff" stroke-width="3.2" />
		<path d="M0 0l24 16M24 0L0 16" stroke="#C8102E" stroke-width="1.9" />
		<path d="M12 0v16M0 8h24" stroke="#fff" stroke-width="5.3" />
		<path d="M12 0v16M0 8h24" stroke="#C8102E" stroke-width="3.2" />
	</svg>
{:else if code === 'bg'}
	<!-- Bulgaria: white / green / red -->
	<svg viewBox="0 0 24 16" class="flag" style="width: {size}" aria-hidden="true">
		<rect width="24" height="16" fill="#fff" />
		<rect width="24" height="10.67" y="5.33" fill="#00966E" />
		<rect width="24" height="5.33" y="10.67" fill="#D62612" />
	</svg>
{:else if code === 'de'}
	<!-- Germany: black / red / gold -->
	<svg viewBox="0 0 24 16" class="flag" style="width: {size}" aria-hidden="true">
		<rect width="24" height="16" fill="#000" />
		<rect width="24" height="10.67" y="5.33" fill="#DD0000" />
		<rect width="24" height="5.33" y="10.67" fill="#FFCE00" />
	</svg>
{:else if code === 'ru'}
	<!-- Russia: white / blue / red -->
	<svg viewBox="0 0 24 16" class="flag" style="width: {size}" aria-hidden="true">
		<rect width="24" height="16" fill="#fff" />
		<rect width="24" height="10.67" y="5.33" fill="#0039A6" />
		<rect width="24" height="5.33" y="10.67" fill="#D52B1E" />
	</svg>
{/if}

<style>
	.flag {
		display: block;
		height: auto;
		aspect-ratio: 3 / 2;
		border-radius: 2px;
		flex-shrink: 0;
	}
</style>
