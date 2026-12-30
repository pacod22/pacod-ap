<script lang="ts">
	/**
	 * "Reveal — hold to ask".
	 *
	 * A press-and-hold button whose ring fills over ~1.1 s. The hold is not
	 * friction for its own sake: it is the one irreversible, metered action in
	 * the product (it spends a reading credit and a real API call), and holding
	 * makes that deliberate in a way a tap does not.
	 *
	 * Accessibility is not sacrificed for the effect: Enter/Space fire it
	 * immediately, because a keyboard user cannot "hold" a button in any
	 * meaningful way, and a screen reader announces it as an ordinary button.
	 */
	import { onMount } from 'svelte';

	interface Props {
		label: string;
		hint: string;
		disabled?: boolean;
		onFire: () => void;
	}
	let { label, hint, disabled = false, onFire }: Props = $props();

	const HOLD_MS = 1100;

	let progress = $state(0); // 0..1
	let raf = 0;
	let startedAt = 0;
	let fired = false;

	function tick(now: number) {
		progress = Math.min(1, (now - startedAt) / HOLD_MS);
		if (progress >= 1) {
			if (!fired) {
				fired = true;
				// A short pulse at the moment of commitment, where the device allows.
				navigator.vibrate?.(18);
				onFire();
			}
			return;
		}
		raf = requestAnimationFrame(tick);
	}

	function begin(e: PointerEvent) {
		if (disabled || fired) return;
		(e.currentTarget as HTMLElement).setPointerCapture?.(e.pointerId);
		startedAt = performance.now();
		raf = requestAnimationFrame(tick);
	}

	function cancel() {
		cancelAnimationFrame(raf);
		if (!fired) progress = 0; // let go early → the ring drains, nothing spent
	}

	function keyFire(e: KeyboardEvent) {
		if (disabled || fired) return;
		if (e.key !== 'Enter' && e.key !== ' ') return;
		e.preventDefault();
		fired = true;
		progress = 1;
		onFire();
	}

	// Not `onDestroy`: that runs on the server too, where there are no animation
	// frames, and reading a reading's photos again opens at this button.
	onMount(() => () => cancelAnimationFrame(raf));

	// Circumference of the r=68 ring, for the stroke-dash trick.
	const C = 2 * Math.PI * 68;
	let dash = $derived(C * (1 - progress));
</script>

<div class="wrap">
	<button
		class="dial"
		{disabled}
		aria-label={label}
		onpointerdown={begin}
		onpointerup={cancel}
		onpointercancel={cancel}
		onpointerleave={cancel}
		onkeydown={keyFire}
	>
		<svg class="dial-ring" viewBox="0 0 160 160" aria-hidden="true">
			<circle cx="80" cy="80" r="76" class="halo" />
			<circle cx="80" cy="80" r="68" class="track" />
			<circle
				cx="80"
				cy="80"
				r="68"
				class="fill"
				style="stroke-dasharray:{C};stroke-dashoffset:{dash}"
			/>
		</svg>
		<span class="core" class:armed={progress > 0}>
			<span class="r-display label">{label}</span>
			<span class="hint">{hint}</span>
		</span>
	</button>
</div>

<style>
	.wrap {
		display: grid;
		place-items: center;
		padding: 0.5rem 0;
	}
	.dial {
		position: relative;
		width: 12rem;
		height: 12rem;
		border: none;
		background: none;
		padding: 0;
		cursor: pointer;
		touch-action: none; /* holding must not scroll the page */
		-webkit-tap-highlight-color: transparent;
	}
	.dial:disabled {
		opacity: 0.4;
		cursor: not-allowed;
	}

	/* Not `ring`: that is a Tailwind utility, whose box-shadow drew a square here. */
	.dial-ring {
		position: absolute;
		inset: 0;
		width: 100%;
		height: 100%;
		transform: rotate(-90deg); /* fill starts at 12 o'clock */
	}
	.halo,
	.track {
		fill: none;
		stroke: color-mix(in srgb, var(--r-accent) 35%, transparent);
		stroke-width: 1.5;
		stroke-dasharray: 4 7;
	}
	.halo {
		stroke: color-mix(in srgb, var(--r-accent) 22%, transparent);
	}
	.fill {
		fill: none;
		stroke: var(--r-accent);
		stroke-width: 5;
		stroke-linecap: round;
		transition: stroke-dashoffset 0.08s linear;
	}

	.core {
		position: absolute;
		inset: 1.75rem;
		border-radius: 999px;
		background: var(--r-accent);
		box-shadow: 0 0 0 10px color-mix(in srgb, var(--r-accent) 16%, transparent);
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: 0.25rem;
		color: #fff;
		transition:
			transform 0.15s ease,
			box-shadow 0.15s ease;
	}
	.core.armed {
		transform: scale(0.96);
		box-shadow: 0 0 0 18px color-mix(in srgb, var(--r-accent) 10%, transparent);
	}
	.label {
		font-size: 1.0625rem;
	}
	.hint {
		font-size: 0.5625rem;
		font-weight: 600;
		letter-spacing: 0.1em;
		text-transform: uppercase;
		color: rgba(255, 255, 255, 0.78);
	}
</style>
