<script lang="ts">
	/**
	 * A reading: guide → capture → review → ask → working, then the result.
	 *
	 * One route with a step machine rather than several routes, because the
	 * photos live in memory as Blobs until the user commits: a navigation between
	 * steps would discard them. What is photographed, in how many shots and with
	 * which overlay is the kind's (the agent's reading spec).
	 */
	import { onDestroy } from 'svelte';
	import { goto } from '$app/navigation';
	import { m } from '#lib/paraglide/messages.js';
	import { getLocale } from '#lib/paraglide/runtime.js';
	import CameraCapture from '#lib/components/reading/CameraCapture.svelte';
	import GuideImage from '#lib/components/reading/GuideImage.svelte';
	import HoldToReveal from '#lib/components/reading/HoldToReveal.svelte';
	import PhotoCropper from '#lib/components/reading/PhotoCropper.svelte';
	import { createReading, streamReading } from '#lib/features/readings/index.ts';
	import { useReadingApp } from '#lib/features/readings/context.ts';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	const app = useReadingApp();

	// Derived, not captured: SvelteKit reuses this component across a param
	// change, so a plain `const` would go stale when the kind changes.
	const kind = $derived(app.kind(data.kindId)!);
	const slots = $derived(kind.slots);
	const total = $derived(slots.length);
	const brand = $derived(app.t('brand', m.reading_brand()));

	type Step = 'guide' | 'capture' | 'review' | 'ask' | 'working';
	let step = $state<Step>('guide');

	interface Shot {
		/** What will be uploaded — the crop, once there is one. */
		blob: Blob;
		/** Object URL of `blob`, for the thumbnails. */
		url: string;
		/** The full frame, kept so a crop can be re-cut or undone without a retake. */
		original: Blob;
		cropped: boolean;
	}
	let shots = $state<Shot[]>([]);
	let question = $state('');
	let progress = $state(0);
	let stageLine = $state('');
	let failure = $state('');

	const index = $derived(shots.length); // which shot we are on
	const complete = $derived(shots.length >= total);
	const slot = $derived(slots[Math.min(index, total - 1)]);
	const slotTitle = (i: number) => app.l(slots[i]?.title, m.reading_photo_n({ n: i + 1 }));

	// Release the object URLs when the flow goes away. `onDestroy`, not an
	// `$effect` cleanup: an effect that read `shots` would re-run on every
	// capture and its *previous* cleanup would revoke URLs still on screen.
	onDestroy(() => {
		shots.forEach((s) => URL.revokeObjectURL(s.url));
		if (cropSrc) URL.revokeObjectURL(cropSrc);
	});

	// Switching kind mid-flow starts a new reading: the shots taken for one kind
	// mean nothing for another. Handled on the *transition*, not in a cleanup, so
	// it never fires on the success path. A plain variable, not $state: the
	// effect must not re-run because of its own bookkeeping.
	let lastKind: string | undefined;
	$effect(() => {
		const current = data.kindId;
		if (lastKind === undefined || current === lastKind) {
			lastKind = current;
			return;
		}
		lastKind = current;
		closeCrop();
		shots.forEach((s) => URL.revokeObjectURL(s.url));
		shots = [];
		question = '';
		step = 'guide';
	});

	function keep(blob: Blob) {
		shots = [...shots, { blob, url: URL.createObjectURL(blob), original: blob, cropped: false }];
		if (shots.length >= total) step = 'review';
	}

	function retake(i: number) {
		URL.revokeObjectURL(shots[i].url);
		// Drop this shot and everything after it: the shots are a sequence, and
		// re-taking one means the ones after it may no longer match it.
		shots = shots.slice(0, i);
		step = 'capture';
	}

	// ---- Cropping ------------------------------------------------------------
	// Unlike `retake`, cropping replaces ONE shot in place: the sequence is intact,
	// so nothing after it is invalidated and the step never leaves 'review'.
	let cropIndex = $state<number | null>(null);
	// A second object URL, minted from the *original* so every crop is cut from the
	// full frame rather than from the previous crop. Owned by open/close.
	let cropSrc = $state('');

	function openCrop(i: number) {
		closeCrop();
		cropSrc = URL.createObjectURL(shots[i].original);
		cropIndex = i;
	}

	function closeCrop() {
		if (cropSrc) URL.revokeObjectURL(cropSrc);
		cropSrc = '';
		cropIndex = null;
	}

	function replaceShot(i: number, blob: Blob, cropped: boolean) {
		URL.revokeObjectURL(shots[i].url);
		shots = shots.map((s, j) =>
			j === i ? { ...s, blob, url: URL.createObjectURL(blob), cropped } : s
		);
		closeCrop();
	}

	function applyCrop(blob: Blob) {
		if (cropIndex !== null) replaceShot(cropIndex, blob, true);
	}

	function restoreFull() {
		if (cropIndex !== null) replaceShot(cropIndex, shots[cropIndex].original, false);
	}

	async function ask() {
		step = 'working';
		failure = '';
		progress = 4;
		stageLine = app.l(kind.opening, m.reading_stage_opening());
		try {
			const reading = await createReading({
				kind: kind.id,
				profileId: data.agent!.id,
				language: getLocale(),
				question: question.trim() || null,
				photos: shots.map((s) => s.blob),
				agentVariant: data.variant
			});
			// The waiting screen's lines are the agent's, sent by the server in the
			// reading's language.
			await streamReading(reading.id, (ev) => {
				if (ev.type === 'stage') {
					progress = ev.pct;
					if (ev.line) stageLine = ev.line;
				}
			});
			await goto(`/readings/${reading.id}`, { replace: true });
		} catch (e) {
			failure = (e as Error).message || m.reading_error_generic();
			step = 'ask';
		}
	}
</script>

<svelte:head>
	<title>{app.l(kind.label, kind.id)} · {brand}</title>
</svelte:head>

<main class="r-shell r-shell-wide">
	<!-- Progress rail, present on every step -->
	<div class="rail">
		<a class="back" href="/read" aria-label={m.reading_back()}>←</a>
		<div class="bar">
			<div
				class="bar-fill"
				style="width:{step === 'guide'
					? 12
					: step === 'capture'
						? 12 + (index / total) * 58
						: step === 'review'
							? 78
							: 92}%"
			></div>
		</div>
		<span class="rail-count">
			{step === 'capture' ? `${index + 1}/${total}` : ''}
		</span>
	</div>

	{#if step === 'guide'}
		<section class="r-rise">
			<h1 class="r-display step-title">{app.kt(kind, 'guide_title', m.reading_guide_title())}</h1>
			<GuideImage svg={kind.guide.svg} caption={app.l(kind.guide.caption)} />

			{#if app.l(kind.guide.good) || app.l(kind.guide.bad)}
				<div class="examples">
					<div class="example good">
						<span class="r-hand tick">{m.reading_guide_good()}</span>
						<p>{app.l(kind.guide.good)}</p>
					</div>
					<div class="example bad">
						<span class="r-hand tick">{m.reading_guide_bad()}</span>
						<p>{app.l(kind.guide.bad)}</p>
					</div>
				</div>
			{/if}

			<ol class="steps">
				{#each slots as s, i (s.label)}
					<li>
						<span class="dot" aria-hidden="true">{i + 1}</span>
						<div>
							<strong>{slotTitle(i)}</strong>
							<span>{app.l(s.hint)}</span>
						</div>
					</li>
				{/each}
			</ol>

			<button class="r-btn r-btn-ink wide" onclick={() => (step = 'capture')}>
				{m.reading_guide_ready()}
			</button>
			<button class="r-btn-quiet centred" onclick={() => (step = 'capture')}>
				{m.reading_guide_skip()}
			</button>
		</section>
	{:else if step === 'capture'}
		<section class="r-rise">
			<CameraCapture
				guide={slot.capture.guide}
				auto={slot.capture.auto}
				step={index}
				{total}
				instruction={slotTitle(index)}
				detail={app.l(slot.hint)}
				onCapture={keep}
			/>

			<div class="coverage">
				<span class="r-eyebrow">{m.reading_coverage()}</span>
				<div class="pips">
					{#each Array(total) as _, i (i)}
						<span class="pip" class:done={i < shots.length}></span>
					{/each}
				</div>
				<span class="coverage-note">{m.reading_coverage_note({ done: shots.length, total })}</span>
			</div>

			{#if shots.length}
				<div class="thumbs">
					{#each shots as shot, i (i)}
						<button class="thumb" onclick={() => retake(i)} title={m.reading_retake()}>
							<img src={shot.url} alt={m.reading_photo_n({ n: i + 1 })} />
							<span class="thumb-tag">{i + 1} ✓</span>
						</button>
					{/each}
				</div>
			{/if}
		</section>
	{:else if step === 'review'}
		<section class="r-rise">
			<h1 class="r-display step-title">{m.reading_review_title({ count: shots.length })}</h1>
			<p class="lede">{app.kt(kind, 'review_sub', m.reading_review_sub())}</p>

			<div class="review-grid">
				{#each shots as shot, i (i)}
					<figure class="review-shot">
						<img src={shot.url} alt={m.reading_photo_n({ n: i + 1 })} />
						{#if shot.cropped}
							<span class="cropped-tag">✂ {m.reading_cropped()}</span>
						{/if}
						<figcaption>
							<span class="shot-label">{slotTitle(i)}</span>
							<div class="shot-acts">
								<button class="r-btn-quiet" onclick={() => openCrop(i)}>{m.reading_crop()}</button>
								<button class="r-btn-quiet" onclick={() => retake(i)}>{m.reading_retake()}</button>
							</div>
						</figcaption>
					</figure>
				{/each}
			</div>

			<button class="r-btn r-btn-ink wide" onclick={() => (step = 'ask')}>
				{m.reading_review_continue()}
			</button>
		</section>
	{:else if step === 'ask'}
		<section class="ask r-dark r-rise">
			<p class="r-eyebrow">{m.reading_photos_ready({ count: shots.length })}</p>
			<h1 class="r-display ask-title">{app.kt(kind, 'ask_title', m.reading_ask_title())}</h1>

			<label class="question">
				<span>{app.kt(kind, 'question_label', m.reading_question_label())}</span>
				<textarea
					bind:value={question}
					rows="2"
					maxlength="400"
					placeholder={app.l(kind.question_placeholder, m.reading_question_placeholder())}
				></textarea>
			</label>

			<HoldToReveal
				label={app.kt(kind, 'reveal', m.reading_reveal())}
				hint={m.reading_hold_to_ask()}
				disabled={!complete}
				onFire={ask}
			/>

			<p class="cost-note">{m.reading_one_credit()}</p>
			{#if failure}<p class="failure">{failure}</p>{/if}
			<button class="r-btn-quiet" onclick={() => (step = 'review')}
				>{m.reading_back_to_photos()}</button
			>
		</section>
	{:else}
		<section class="working r-dark">
			<div class="orb" aria-hidden="true">
				<span class="o o1"></span>
				<span class="o o2"></span>
				<span class="o o3"></span>
			</div>
			<div
				class="progress"
				role="progressbar"
				aria-valuenow={progress}
				aria-valuemin="0"
				aria-valuemax="100"
			>
				<div class="progress-fill" style="width:{progress}%"></div>
			</div>
			<p class="stage-line r-display">{stageLine}</p>
			<p class="stage-pct">{progress}%</p>
		</section>
	{/if}

	<!-- Kept inside the layout's `.reading-app` subtree: the cropper's tokens are
	     scoped to it, so a portal to <body> would render it unstyled. -->
	{#if cropIndex !== null}
		<PhotoCropper
			crop={slots[cropIndex].crop}
			hint={app.kt(kind, 'crop_hint', m.reading_crop_hint())}
			src={cropSrc}
			label={slotTitle(cropIndex)}
			cropped={shots[cropIndex].cropped}
			onApply={applyCrop}
			onRestore={restoreFull}
			onCancel={closeCrop}
		/>
	{/if}
</main>

<style>
	.rail {
		display: flex;
		align-items: center;
		gap: 0.625rem;
		padding: 0.5rem 0 1rem;
	}
	.back {
		text-decoration: none;
		color: var(--r-ink);
		font-size: 1rem;
		line-height: 1;
	}
	.bar {
		flex: 1;
		height: 4px;
		border-radius: 99px;
		background: var(--r-ink-12);
		overflow: hidden;
	}
	.bar-fill {
		height: 100%;
		background: var(--r-accent);
		border-radius: 99px;
		transition: width 0.35s ease;
	}
	.rail-count {
		font:
			600 0.625rem ui-monospace,
			monospace;
		color: var(--r-ink-45);
	}

	.step-title {
		margin: 0 0 0.875rem;
		font-size: 1.4375rem;
	}
	.lede {
		margin: -0.5rem 0 1rem;
		font-size: 0.8125rem;
		color: var(--r-ink-60);
	}
	.wide {
		width: 100%;
		margin-top: 1rem;
	}
	.centred {
		display: block;
		margin: 0.375rem auto 0;
	}

	.examples {
		display: grid;
		grid-template-columns: 1fr 1fr;
		gap: 0.75rem;
		margin: 0.875rem 0;
	}
	.example {
		padding: 0.75rem;
		border-radius: var(--r-radius-tile);
		border: 2px solid;
		font-size: 0.6875rem;
		line-height: 1.4;
	}
	.example p {
		margin: 0.25rem 0 0;
		color: var(--r-ink-60);
	}
	.example.good {
		border-color: var(--r-ok);
		background: var(--r-ok-soft);
	}
	.example.good .tick {
		color: var(--r-ok-deep);
	}
	.example.bad {
		border-color: color-mix(in srgb, var(--r-accent-deep) 60%, transparent);
		background: var(--r-accent-soft);
	}
	.example.bad .tick {
		color: var(--r-accent-deep);
	}
	.tick {
		font-size: 0.8125rem;
	}

	.steps {
		list-style: none;
		margin: 1rem 0 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 0.625rem;
	}
	.steps li {
		display: flex;
		gap: 0.625rem;
		align-items: flex-start;
	}
	.steps div {
		display: flex;
		flex-direction: column;
	}
	.steps strong {
		font-size: 0.71875rem;
	}
	.steps span:not(.dot) {
		font-size: 0.65625rem;
		color: var(--r-ink-60);
	}
	.dot {
		flex: none;
		width: 1.125rem;
		height: 1.125rem;
		border-radius: 999px;
		background: var(--r-ok);
		color: var(--r-on-accent);
		font: 600 0.625rem var(--r-font-body);
		display: grid;
		place-items: center;
	}

	.coverage {
		display: flex;
		align-items: center;
		gap: 0.625rem;
		margin-top: 0.875rem;
	}
	.pips {
		flex: 1;
		display: flex;
		gap: 3px;
	}
	.pip {
		flex: 1;
		height: 7px;
		border-radius: 99px;
		background: var(--r-ink-12);
	}
	.pip.done {
		background: var(--r-ok);
	}
	.coverage-note {
		font-size: 0.625rem;
		color: var(--r-ink-45);
	}

	.thumbs {
		display: flex;
		gap: 0.625rem;
		margin-top: 0.75rem;
	}
	.thumb {
		position: relative;
		width: 5.25rem;
		height: 5.25rem;
		padding: 0;
		border: 2px solid var(--r-ok);
		border-radius: var(--r-radius-tile);
		overflow: hidden;
		cursor: pointer;
		background: none;
	}
	.thumb img {
		width: 100%;
		height: 100%;
		object-fit: cover;
	}
	.thumb-tag {
		position: absolute;
		left: 0.25rem;
		bottom: 0.25rem;
		padding: 0.0625rem 0.3125rem;
		border-radius: 5px;
		background: color-mix(in srgb, var(--r-dark) 70%, transparent);
		color: color-mix(in srgb, var(--r-ok) 25%, white);
		font: 600 0.5625rem var(--r-font-body);
	}

	.review-grid {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(7.5rem, 1fr));
		gap: 0.625rem;
	}
	.review-shot {
		position: relative;
		margin: 0;
		border-radius: var(--r-radius-tile);
		overflow: hidden;
		border: 2px solid var(--r-ok);
	}
	.review-shot img {
		display: block;
		width: 100%;
		aspect-ratio: 1;
		object-fit: cover;
	}
	.cropped-tag {
		position: absolute;
		left: 0.25rem;
		top: 0.25rem;
		padding: 0.0625rem 0.3125rem;
		border-radius: 5px;
		background: color-mix(in srgb, var(--r-dark) 70%, transparent);
		color: color-mix(in srgb, var(--r-ok) 25%, white);
		font: 600 0.5625rem var(--r-font-body);
	}
	/* Column, not a row: at the grid's narrowest column (~7.5rem) a label plus two
	   buttons on one line wraps into a mess. */
	.review-shot figcaption {
		display: flex;
		flex-direction: column;
		gap: 0.125rem;
		padding: 0.3125rem 0.5rem;
		font-size: 0.625rem;
		background: var(--r-ok-soft);
	}
	.shot-label {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.shot-acts {
		display: flex;
		gap: 0.625rem;
	}

	/* ---------- Ask ---------- */
	.ask {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 0.875rem;
		padding: 2rem 1.5rem 1.75rem;
		border-radius: 26px;
		text-align: center;
	}
	.ask-title {
		margin: 0;
		font-size: 1.625rem;
		color: var(--r-on-dark);
	}
	.question {
		width: 100%;
		display: flex;
		flex-direction: column;
		gap: 0.375rem;
		text-align: left;
	}
	.question span {
		font-size: 0.6875rem;
		color: var(--r-on-dark-35);
	}
	.question textarea {
		width: 100%;
		resize: none;
		padding: 0.625rem 0.75rem;
		border-radius: 14px;
		border: 1.5px solid color-mix(in srgb, var(--r-on-dark) 22%, transparent);
		background: color-mix(in srgb, var(--r-on-dark) 6%, transparent);
		color: var(--r-on-dark);
		font: 400 0.8125rem var(--r-font-body);
	}
	.question textarea::placeholder {
		color: color-mix(in srgb, var(--r-on-dark) 30%, transparent);
	}
	.cost-note {
		margin: 0;
		font-size: 0.6875rem;
		color: var(--r-on-dark-35);
	}
	.failure {
		margin: 0;
		font-size: 0.75rem;
		color: var(--r-accent-light);
	}

	/* ---------- Working ---------- */
	.working {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 1.125rem;
		padding: 3rem 1.75rem;
		border-radius: 26px;
		text-align: center;
		min-height: 24rem;
		justify-content: center;
	}
	.orb {
		position: relative;
		width: 9rem;
		height: 9rem;
		display: grid;
		place-items: center;
	}
	.o {
		position: absolute;
		border-radius: 999px;
		border: 1.5px dashed color-mix(in srgb, var(--r-accent) 55%, transparent);
		animation: r-breathe 3s ease-in-out infinite;
	}
	.o1 {
		inset: 0;
	}
	.o2 {
		inset: 1.125rem;
		animation-delay: 0.4s;
	}
	.o3 {
		inset: 2.25rem;
		background: color-mix(in srgb, var(--r-accent) 18%, transparent);
		animation-delay: 0.8s;
	}
	.progress {
		width: 100%;
		max-width: 18rem;
		height: 6px;
		border-radius: 99px;
		background: var(--r-on-dark-18);
		overflow: hidden;
	}
	.progress-fill {
		height: 100%;
		background: var(--r-ok);
		border-radius: 99px;
		transition: width 0.6s ease;
	}
	.stage-line {
		margin: 0;
		font-size: 1.0625rem;
		color: var(--r-on-dark);
		max-width: 20rem;
	}
	.stage-pct {
		margin: 0;
		font:
			600 0.6875rem ui-monospace,
			monospace;
		color: var(--r-on-dark-35);
	}
</style>
