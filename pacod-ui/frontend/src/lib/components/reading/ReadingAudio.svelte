<script lang="ts">
	/**
	 * "Hear the reading": a slim bar, or the big circular player (ambient mode).
	 *
	 * Two engines behind one button. The server voice is the good one: a real
	 * mp3, downloadable and shareable. When it is switched off or the proxy has
	 * no voice registered, we fall back to the browser's own `speechSynthesis`,
	 * which is worse but always there — so "option for audio" is never missing,
	 * only ever plainer. The user is told which one they are hearing rather than
	 * being left to wonder why it sounds different.
	 */
	import { onDestroy } from 'svelte';
	import { m } from '#lib/paraglide/messages.js';
	import { generateAudio, audioUrl } from '#lib/features/readings/index.ts';
	import { useReadingApp } from '#lib/features/readings/context.ts';

	interface Props {
		/** Omitted on the public share page, which cannot generate audio. */
		readingId?: string;
		/** Direct URL when one is already known (the share page). */
		src?: string;
		/** Spoken text for the browser fallback. */
		text: string;
		/** BCP-47-ish language code for the fallback voice. */
		language?: string;
		/** The big circular player rather than the slim bar. */
		ambient?: boolean;
	}
	let { readingId, src, text, language = 'en', ambient = false }: Props = $props();

	const app = useReadingApp();

	type Engine = 'server' | 'browser';
	let engine = $state<Engine>('server');
	// `src` when the caller already knows the URL (the share page); otherwise
	// filled in once we have asked the server to render one. Kept as an override
	// over the prop rather than a copy of it, so a prop change still wins.
	let generated = $state<string | null>(null);
	let audioSrc = $derived(generated ?? src ?? null);
	let el = $state<HTMLAudioElement | null>(null);
	let playing = $state(false);
	let preparing = $state(false);
	let position = $state(0);
	let duration = $state(0);
	let failed = $state(false);

	async function toggle() {
		if (playing) return stop();
		if (engine === 'browser') return speakInBrowser();

		if (!audioSrc) {
			if (!readingId) return startBrowserFallback();
			preparing = true;
			try {
				const ok = await generateAudio(readingId);
				if (!ok) return startBrowserFallback();
				generated = audioUrl(readingId);
			} catch {
				return startBrowserFallback();
			} finally {
				preparing = false;
			}
		}
		// Wait a tick for <audio src> to bind before playing.
		queueMicrotask(() => el?.play().catch(() => startBrowserFallback()));
	}

	function startBrowserFallback() {
		preparing = false;
		if (!('speechSynthesis' in globalThis)) {
			failed = true;
			return;
		}
		engine = 'browser';
		speakInBrowser();
	}

	function speakInBrowser() {
		const synth = globalThis.speechSynthesis;
		synth.cancel();
		const utter = new SpeechSynthesisUtterance(text);
		utter.lang = language === 'bg' ? 'bg-BG' : language;
		utter.rate = 0.92; // unhurried: a reading is listened to, not skimmed
		utter.onend = () => (playing = false);
		utter.onerror = () => {
			playing = false;
			failed = true;
		};
		playing = true;
		synth.speak(utter);
	}

	function stop() {
		playing = false;
		el?.pause();
		globalThis.speechSynthesis?.cancel();
	}

	onDestroy(() => globalThis.speechSynthesis?.cancel());

	function seek(e: Event) {
		const bar = e.currentTarget as HTMLElement;
		const rect = bar.getBoundingClientRect();
		const ratio = ((e as PointerEvent).clientX - rect.left) / rect.width;
		if (el && duration) el.currentTime = Math.max(0, Math.min(1, ratio)) * duration;
	}

	// Keyboard equivalent of the click-to-seek bar (it is a slider to assistive tech).
	function seekKey(e: KeyboardEvent) {
		if (!el || !duration) return;
		const step =
			e.key === 'ArrowRight' || e.key === 'ArrowUp'
				? 5
				: e.key === 'ArrowLeft' || e.key === 'ArrowDown'
					? -5
					: 0;
		if (!step) return;
		e.preventDefault();
		el.currentTime = Math.max(0, Math.min(duration, el.currentTime + step));
	}

	function clock(s: number): string {
		if (!Number.isFinite(s)) return '0:00';
		return `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`;
	}
</script>

{#if audioSrc}
	<audio
		bind:this={el}
		src={audioSrc}
		preload="none"
		onplay={() => (playing = true)}
		onpause={() => (playing = false)}
		onended={() => (playing = false)}
		ontimeupdate={() => (position = el?.currentTime ?? 0)}
		onloadedmetadata={() => (duration = el?.duration ?? 0)}
	></audio>
{/if}

{#if ambient}
	<div class="ambient r-dark">
		<button class="rings" onclick={toggle} disabled={preparing} aria-label={m.reading_audio_play()}>
			<span class="r r1" class:live={playing}></span>
			<span class="r r2" class:live={playing}></span>
			<span class="r r3" class:live={playing}></span>
			<span class="knob">{playing ? '❙❙' : '▶'}</span>
		</button>
		<p class="ambient-note">
			{preparing
				? app.t('audio_preparing', m.reading_audio_preparing())
				: engine === 'browser'
					? m.reading_audio_browser_voice()
					: app.t('audio_hear', m.reading_audio_hear())}
		</p>
	</div>
{:else}
	<div class="bar r-dark">
		<button class="play" onclick={toggle} disabled={preparing} aria-label={m.reading_audio_play()}>
			{playing ? '❙❙' : '▶'}
		</button>
		<div class="meta">
			<span class="title">
				{preparing
					? app.t('audio_preparing', m.reading_audio_preparing())
					: engine === 'browser'
						? m.reading_audio_browser_voice()
						: duration
							? app.t('audio_hear_len', m.reading_audio_hear_len({ length: clock(duration) }), {
									length: clock(duration)
								})
							: app.t('audio_hear', m.reading_audio_hear())}
			</span>
			<div
				class="track"
				role="slider"
				tabindex="0"
				aria-valuemin="0"
				aria-valuemax={Math.round(duration || 0)}
				aria-valuenow={Math.round(position)}
				aria-valuetext={clock(position)}
				onclick={seek}
				onkeydown={seekKey}
			>
				<div class="head" style="width:{duration ? (position / duration) * 100 : 0}%"></div>
			</div>
		</div>
	</div>
{/if}

{#if failed}
	<p class="failed">{m.reading_audio_unavailable()}</p>
{/if}

<style>
	.bar {
		display: flex;
		align-items: center;
		gap: 0.75rem;
		padding: 0.75rem 0.875rem;
		border-radius: 999px;
	}
	.play {
		flex: none;
		width: 2.375rem;
		height: 2.375rem;
		border-radius: 999px;
		border: none;
		background: var(--r-accent);
		color: #fff;
		font-size: 0.8125rem;
		cursor: pointer;
	}
	.play:disabled {
		opacity: 0.55;
	}
	.meta {
		flex: 1;
		display: flex;
		flex-direction: column;
		gap: 0.25rem;
		min-width: 0;
	}
	.title {
		font-size: 0.6875rem;
		font-weight: 600;
		color: var(--r-on-dark);
	}
	.track {
		height: 4px;
		border-radius: 99px;
		background: color-mix(in srgb, var(--r-on-dark) 20%, transparent);
		cursor: pointer;
	}
	.head {
		height: 100%;
		border-radius: 99px;
		background: var(--r-accent);
	}

	.ambient {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 0.75rem;
		padding: 1.25rem;
		border-radius: 18px;
	}
	.rings {
		position: relative;
		width: 7rem;
		height: 7rem;
		border: none;
		background: none;
		cursor: pointer;
		display: grid;
		place-items: center;
	}
	.r {
		position: absolute;
		border-radius: 999px;
		border: 1.5px dashed color-mix(in srgb, var(--r-accent) 50%, transparent);
	}
	.r1 {
		inset: 0;
	}
	.r2 {
		inset: 0.75rem;
	}
	.r3 {
		inset: 1.5rem;
	}
	/* The rings only breathe while the reading is spoken — motion means sound. */
	.r.live {
		animation: r-breathe 2.4s ease-in-out infinite;
	}
	.r2.live {
		animation-delay: 0.25s;
	}
	.r3.live {
		animation-delay: 0.5s;
	}
	.knob {
		width: 3.5rem;
		height: 3.5rem;
		border-radius: 999px;
		background: color-mix(in srgb, var(--r-accent) 90%, transparent);
		color: #fff;
		display: grid;
		place-items: center;
		font-size: 1rem;
	}
	.ambient-note {
		margin: 0;
		font-size: 0.6875rem;
		color: var(--r-on-dark-35);
	}
	.failed {
		margin: 0.5rem 0 0;
		font-size: 0.6875rem;
		color: var(--r-ink-45);
		text-align: center;
	}
</style>
