<script lang="ts">
	/**
	 * A reading: guide → capture → review → ask → working, then the result. A kind that can
	 * be drawn on the screen (`draw`) starts with the choice: way → draw → ask → working, or
	 * the photo's way.
	 *
	 * One route with a step machine rather than several routes, because the
	 * photos live in memory as Blobs until the user commits: a navigation between
	 * steps would discard them. What is photographed, in how many shots and with
	 * which overlay is the kind's (the agent's reading spec).
	 *
	 * A photo that is sent is paid for, whether it can be read or not. So a slot can ask
	 * for a check here first (`capture.quality`, quality.ts): review then advises against
	 * a poor photo, and never forbids it. A kind with `refusals` can still have a photo
	 * turned down by its reader: the flow then returns to the review with the reason and
	 * the question kept, and the same photos cannot be sent again as they are.
	 *
	 * With `?from=` (`data.from`) the photos are those of an existing reading, read
	 * again: the flow opens at `ask` and has no guide, capture or review. The draw of a
	 * drawn one is sent along: its picture is not a photo to be looked at.
	 */
	import { onDestroy, untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { m } from '#lib/paraglide/messages.js';
	import { getLocale } from '#lib/paraglide/runtime.js';
	import CameraCapture from '#lib/components/reading/CameraCapture.svelte';
	import DrawSpread from '#lib/components/reading/DrawSpread.svelte';
	import GuideImage from '#lib/components/reading/GuideImage.svelte';
	import HoldToReveal from '#lib/components/reading/HoldToReveal.svelte';
	import PhotoCropper from '#lib/components/reading/PhotoCropper.svelte';
	import {
		createReading,
		fetchLibrary,
		fetchPhotos,
		freshHref,
		PHOTO_REFUSED,
		streamReading,
		type DrawnThing,
		type DrawSpec,
		type KindSpec,
		type LayoutSpec,
		type LibraryEntryHead,
		type Reading,
		type ReadingError
	} from '#lib/features/readings/index.ts';
	import { shuffle, type Face } from '#lib/features/readings/draw.ts';
	import { assessPhoto, type QualityReason } from '#lib/features/readings/quality.ts';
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

	/** The kind as one that can be drawn; null when it is only photographed. */
	const drawable = $derived(
		kind.draw && kind.layout && kind.library
			? (kind as KindSpec & { draw: DrawSpec; layout: LayoutSpec; library: string })
			: null
	);

	type Step = 'way' | 'draw' | 'guide' | 'capture' | 'review' | 'ask' | 'working';
	const firstStep = (): Step => (data.from ? 'ask' : drawable ? 'way' : 'guide');
	let step = $state<Step>(untrack(firstStep));

	interface Shot {
		/** What will be uploaded — the crop, once there is one. */
		blob: Blob;
		/** Object URL of `blob`, for the thumbnails. */
		url: string;
		/** The full frame, kept so a crop can be re-cut or undone without a retake. */
		original: Blob;
		cropped: boolean;
		/** Why it may not be good enough; null when it is, or is not checked. */
		poor: QualityReason | null;
		checking: boolean;
	}
	let shots = $state<Shot[]>([]);
	let question = $state(untrack(() => data.from?.question ?? ''));
	let progress = $state(0);
	let stageLine = $state('');
	let failure = $state('');
	/** The photos the reader turned down, and why. */
	let refused = $state.raw<{ text: string; detail: string; photos: Blob[] } | null>(null);

	// ---- Drawing on the screen -------------------------------------------------
	let library = $state.raw<LibraryEntryHead[] | null>(null);
	let libraryFailed = $state(false);
	let deck = $state.raw<Face[]>([]);
	let taken = $state.raw<number[]>([]);
	/** What was drawn, and its picture; null on the photo's way. */
	let drawn = $state.raw<{ things: DrawnThing[]; picture: Blob } | null>(null);

	function shuffleDeck() {
		drawn = null;
		taken = [];
		deck = shuffle(
			(library ?? []).map((e) => e.id),
			drawable?.draw.reversed ?? 0
		);
	}

	async function startDraw() {
		step = 'draw';
		if (!drawable || library) return;
		const flow = data.kindId;
		libraryFailed = false;
		try {
			const { entries } = await fetchLibrary(drawable.library, {
				profileId: data.agent!.id,
				variant: data.variant
			});
			// Asked for twice (there and back while it loaded): the first one is being drawn from.
			if (flow !== data.kindId || library) return;
			if (entries.length < drawable.layout.positions.length) throw new Error('too few entries');
			library = entries;
			shuffleDeck();
		} catch {
			libraryFailed = flow === data.kindId && !library;
		}
	}

	function keepDraw(things: DrawnThing[], picture: Blob) {
		drawn = { things, picture };
		step = 'ask';
	}

	/** The other way's draw must not be sent with the photos. */
	function startPhoto() {
		drawn = null;
		step = 'guide';
	}

	// ---- Reading a reading's photos again --------------------------------------
	// A finished reading is sent afresh and becomes a new one: interpreting it again
	// only replays the answer it has. One that failed or was never asked is still a
	// draft on the server, so it is interpreted as it stands, with the question it
	// was stored with.
	let storedPhotos = $state.raw<Blob[] | null>(null);
	let photosProblem = $state<'' | 'gone' | 'failed'>('');
	let fetchAttempt = $state(0);
	const unfinished = (r: Reading | null) => (r && r.status !== 'ready' ? r.id : null);
	/** The draft to interpret instead of uploading; its question is fixed. */
	let draftId = $state<string | null>(untrack(() => unfinished(data.from)));

	const backHref = $derived(data.from ? `/readings/${data.from.id}` : '/read');
	const fromId = $derived(data.from?.id);

	// Fetched for a draft as well, although only its id is sent: interpreting takes
	// the credit before it finds that the photos are missing.
	$effect(() => {
		void fetchAttempt;
		const source = fromId ? untrack(() => data.from) : null;
		storedPhotos = null;
		photosProblem = '';
		if (!source) return;
		const abort = new AbortController();
		fetchPhotos(source, abort.signal).then(
			(photos) => {
				if (!abort.signal.aborted) storedPhotos = photos;
			},
			(e) => {
				if (abort.signal.aborted) return;
				photosProblem = (e as ReadingError).httpStatus === 404 ? 'gone' : 'failed';
			}
		);
		return () => abort.abort();
	});

	const index = $derived(shots.length); // which shot we are on
	// The photos of a reading being read again are all it has, however many slots
	// the kind has by now.
	const complete = $derived(
		data.from ? storedPhotos !== null : drawn !== null || shots.length >= total
	);
	/** The question is about a draw, this one's or that of the reading read again. */
	const ofDraw = $derived(data.from ? !!data.from.drawn : drawn !== null);
	const slot = $derived(slots[Math.min(index, total - 1)]);
	const one = $derived(total === 1);
	const checking = $derived(shots.some((s) => s.checking));
	const poorAt = $derived(shots.findIndex((s) => s.poor));
	/** Still the photos that were turned down: they would be again, for another credit. */
	const turnedDown = $derived(
		refused !== null &&
			(!!data.from ||
				(refused.photos.length === shots.length &&
					refused.photos.every((photo, i) => photo === shots[i].blob)))
	);
	const QUALITY: Record<QualityReason, () => string> = {
		blurred: m.reading_quality_blurred,
		dark: m.reading_quality_dark,
		bright: m.reading_quality_bright,
		small: m.reading_quality_small
	};
	/** "Retake" is for a camera; where files come first the next photo may be another file. */
	const anew = (i: number) =>
		slots[i]?.capture.upload === 'first' ? m.reading_another_photo() : m.reading_retake();
	const slotTitle = (i: number) => app.l(slots[i]?.title, m.reading_photo_n({ n: i + 1 }));

	// Release the object URLs when the flow goes away. `onDestroy`, not an
	// `$effect` cleanup: an effect that read `shots` would re-run on every
	// capture and its *previous* cleanup would revoke URLs still on screen.
	onDestroy(() => {
		shots.forEach((s) => URL.revokeObjectURL(s.url));
		if (cropSrc) URL.revokeObjectURL(cropSrc);
	});

	// Switching kind (or the reading being read again) mid-flow starts over: the
	// shots taken for one kind mean nothing for another. Handled on the
	// *transition*, not in a cleanup, so it never fires on the success path. A plain
	// variable, not $state: the effect must not re-run because of its own bookkeeping.
	let lastFlow: string | undefined;
	$effect(() => {
		const current = `${data.kindId}/${fromId ?? ''}`;
		if (lastFlow === undefined || current === lastFlow) {
			lastFlow = current;
			return;
		}
		lastFlow = current;
		closeCrop();
		shots.forEach((s) => URL.revokeObjectURL(s.url));
		shots = [];
		const from = untrack(() => data.from);
		question = from?.question ?? '';
		draftId = unfinished(from);
		failure = '';
		refused = null;
		library = null;
		libraryFailed = false;
		deck = [];
		taken = [];
		drawn = null;
		step = untrack(firstStep);
	});

	/** A photo as it will be sent, checked first where its slot asks for that. */
	function shot(i: number, blob: Blob, original: Blob, cropped: boolean): Shot {
		const check = slots[i]?.capture.quality === 'detail';
		if (check) {
			void assessPhoto(blob).then((report) => {
				shots = shots.map((s) =>
					s.blob === blob ? { ...s, poor: report?.reason ?? null, checking: false } : s
				);
			});
		}
		return { blob, url: URL.createObjectURL(blob), original, cropped, poor: null, checking: check };
	}

	function keep(blob: Blob) {
		shots = [...shots, shot(shots.length, blob, blob, false)];
		if (shots.length >= total) step = 'review';
	}

	function retake(i: number) {
		URL.revokeObjectURL(shots[i].url);
		// Drop this shot and everything after it: the shots are a sequence, and
		// re-taking one means the ones after it may no longer match it.
		shots = shots.slice(0, i);
		step = 'capture';
	}

	/** After a refusal: start over with the instructions. */
	function backToGuide() {
		retake(0);
		step = 'guide';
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
		const next = shot(i, blob, shots[i].original, cropped);
		shots = shots.map((s, j) => (j === i ? next : s));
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
		refused = null;
		progress = 4;
		stageLine = app.l(
			kind.opening,
			ofDraw ? m.reading_library_loading() : m.reading_stage_opening()
		);
		try {
			let id = draftId;
			if (!id) {
				const reading = await createReading({
					kind: kind.id,
					profileId: data.agent!.id,
					language: getLocale(),
					question: question.trim() || null,
					photos: storedPhotos ?? (drawn ? [drawn.picture] : shots.map((s) => s.blob)),
					drawn: data.from ? data.from.drawn : drawn?.things,
					agentVariant: data.variant
				});
				id = reading.id;
				// Should reading them fail now, asking again takes up this draft.
				if (data.from) draftId = id;
			}
			// The waiting screen's lines are the agent's, sent by the server in the
			// reading's language.
			await streamReading(id, (ev) => {
				if (ev.type === 'stage') {
					progress = ev.pct;
					if (ev.line) stageLine = ev.line;
				}
			});
			// Refreshed after a re-read: the way back is a link to a reading, and the
			// copy its hover preloaded is from before this one was finished.
			await goto(`/readings/${id}`, { replace: true, refreshAll: !!data.from });
		} catch (e) {
			const { code, message, detail } = e as ReadingError;
			if (code === PHOTO_REFUSED) {
				refused = { text: message, detail, photos: shots.map((s) => s.blob) };
				step = data.from ? 'ask' : 'review';
				return;
			}
			failure = message || m.reading_error_generic();
			step = 'ask';
		}
	}
</script>

<svelte:head>
	<title>{app.l(kind.label, kind.id)} · {brand}</title>
</svelte:head>

{#snippet refusal()}
	<p class="refusal-title">{app.kt(kind, 'refused_title', m.reading_refused_title())}</p>
	<p>{refused?.text}</p>
	{#if refused?.detail}
		<p class="refusal-seen">{refused.detail}</p>
	{/if}
{/snippet}

<main class="r-shell r-shell-wide">
	<!-- Progress rail, present on every step -->
	<div class="rail">
		{#if drawable && (step === 'draw' || step === 'guide')}
			<button class="back" onclick={() => (step = 'way')} aria-label={m.reading_back()}>←</button>
		{:else}
			<a class="back" href={backHref} aria-label={m.reading_back()}>←</a>
		{/if}
		<div class="bar">
			<div
				class="bar-fill"
				style="width:{step === 'way'
					? 4
					: step === 'guide'
						? 12
						: step === 'draw'
							? 12 + (taken.length / (kind.layout?.positions.length ?? 1)) * 66
							: step === 'capture'
								? 12 + (index / total) * 58
								: step === 'review'
									? 78
									: 92}%"
			></div>
		</div>
		<span class="rail-count">
			{step === 'capture' && !one ? `${index + 1}/${total}` : ''}
		</span>
	</div>

	{#if step === 'way'}
		<section class="r-rise">
			<h1 class="r-display step-title">{app.kt(kind, 'way_title', m.reading_way_title())}</h1>
			<div class="ways">
				<button class="way" onclick={startDraw}>
					<strong class="r-display">{app.kt(kind, 'way_draw', m.reading_way_draw())}</strong>
					<span>{app.kt(kind, 'way_draw_sub', m.reading_way_draw_sub())}</span>
				</button>
				<button class="way" onclick={startPhoto}>
					<strong class="r-display">{app.kt(kind, 'way_photo', m.reading_way_photo())}</strong>
					<span>{app.kt(kind, 'way_photo_sub', m.reading_way_photo_sub())}</span>
				</button>
			</div>
		</section>
	{:else if step === 'draw' && drawable}
		<section class="r-rise">
			<h1 class="r-display step-title">{app.kt(kind, 'draw_title', m.reading_draw_title())}</h1>
			{#if library}
				{#if app.l(drawable.draw.intro)}<p class="lede">{app.l(drawable.draw.intro)}</p>{/if}
				<DrawSpread
					kind={drawable}
					entries={library}
					{deck}
					bind:taken
					onShuffle={shuffleDeck}
					onDone={keepDraw}
				/>
			{:else if libraryFailed}
				<p class="lede" role="alert">{m.reading_library_failed()}</p>
				<button class="r-btn r-btn-ghost" onclick={startDraw}>{m.reading_photos_retry()}</button>
			{:else}
				<p class="lede" role="status">{m.reading_library_loading()}</p>
			{/if}
		</section>
	{:else if step === 'guide'}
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
				{#if kind.guide.steps?.length}
					{#each kind.guide.steps as text, i (i)}
						<li class="told">
							<span class="dot" aria-hidden="true">{i + 1}</span>
							<p>{app.l(text)}</p>
						</li>
					{/each}
				{:else}
					{#each slots as s, i (s.label)}
						<li>
							<span class="dot" aria-hidden="true">{i + 1}</span>
							<div>
								<strong>{slotTitle(i)}</strong>
								<span>{app.l(s.hint)}</span>
							</div>
						</li>
					{/each}
				{/if}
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
				layout={kind.layout}
				upload={slot.capture.upload}
				auto={slot.capture.auto}
				step={index}
				{total}
				instruction={slotTitle(index)}
				detail={app.l(slot.hint)}
				onCapture={keep}
			/>

			{#if !one}
				<div class="coverage">
					<span class="r-eyebrow">{m.reading_coverage()}</span>
					<div class="pips">
						{#each Array(total) as _, i (i)}
							<span class="pip" class:done={i < shots.length}></span>
						{/each}
					</div>
					<span class="coverage-note">{m.reading_coverage_note({ done: shots.length, total })}</span
					>
				</div>
			{/if}

			{#if shots.length}
				<div class="thumbs">
					{#each shots as shot, i (i)}
						<button
							class="thumb"
							class:whole={slots[i].crop === 'free'}
							onclick={() => retake(i)}
							title={anew(i)}
						>
							<img src={shot.url} alt={m.reading_photo_n({ n: i + 1 })} />
							<span class="thumb-tag">{i + 1} ✓</span>
						</button>
					{/each}
				</div>
			{/if}
		</section>
	{:else if step === 'review'}
		<section class="r-rise">
			<h1 class="r-display step-title">
				{one ? m.reading_review_title_one() : m.reading_review_title({ count: shots.length })}
			</h1>
			{#if turnedDown}
				<div class="r-alert r-alert-error notice" role="alert">{@render refusal()}</div>
			{:else}
				<p class="lede">
					{app.kt(kind, 'review_sub', one ? m.reading_review_sub_one() : m.reading_review_sub())}
				</p>
			{/if}

			<div class="review-grid" class:one>
				{#each shots as shot, i (i)}
					<figure
						class="review-shot"
						class:whole={slots[i].crop === 'free'}
						class:poor={shot.poor || turnedDown}
					>
						<img src={shot.url} alt={m.reading_photo_n({ n: i + 1 })} />
						{#if shot.cropped}
							<span class="cropped-tag">✂ {m.reading_cropped()}</span>
						{/if}
						<figcaption>
							<span class="shot-label">{slotTitle(i)}</span>
							<div class="shot-acts">
								<button class="r-btn-quiet" onclick={() => openCrop(i)}>{m.reading_crop()}</button>
								<button class="r-btn-quiet" onclick={() => retake(i)}>{anew(i)}</button>
							</div>
						</figcaption>
					</figure>
				{/each}
			</div>

			{#if turnedDown}
				<button class="r-btn r-btn-ink wide" onclick={() => retake(0)}>{anew(0)}</button>
				<button class="r-btn-quiet centred" onclick={backToGuide}>
					{m.reading_refused_guide()}
				</button>
			{:else if poorAt >= 0}
				<div class="r-alert r-alert-error notice after" role="alert">
					{#each shots as shot, i (i)}
						{#if shot.poor}
							<p>{one ? '' : `${slotTitle(i)}: `}{QUALITY[shot.poor]()}</p>
						{/if}
					{/each}
					<p class="refusal-seen">{m.reading_quality_counts()}</p>
				</div>
				<button class="r-btn r-btn-ink wide" onclick={() => retake(poorAt)}>{anew(poorAt)}</button>
				<button class="r-btn-quiet centred" onclick={() => (step = 'ask')}>
					{m.reading_quality_use_anyway()}
				</button>
			{:else}
				<button class="r-btn r-btn-ink wide" disabled={checking} onclick={() => (step = 'ask')}>
					{checking
						? m.reading_quality_checking()
						: one
							? m.reading_review_continue_one()
							: m.reading_review_continue()}
				</button>
			{/if}
		</section>
	{:else if step === 'ask'}
		<section class="ask r-dark r-rise">
			{#if ofDraw && (!data.from || storedPhotos)}
				<p class="r-eyebrow">{app.kt(kind, 'drawn_ready', m.reading_drawn_ready())}</p>
			{:else if !data.from || storedPhotos}
				<p class="r-eyebrow">
					{(storedPhotos?.length ?? shots.length) === 1
						? m.reading_photos_ready_one()
						: m.reading_photos_ready({ count: storedPhotos?.length ?? shots.length })}
				</p>
			{:else if !photosProblem}
				<p class="r-eyebrow" role="status">
					{ofDraw
						? m.reading_library_loading()
						: app.t(
								'photos_fetching',
								one ? m.reading_photo_fetching() : m.reading_photos_fetching()
							)}
				</p>
			{/if}
			<h1 class="r-display ask-title">{app.kt(kind, 'ask_title', m.reading_ask_title())}</h1>

			<label class="question">
				<span>{app.kt(kind, 'question_label', m.reading_question_label())}</span>
				<textarea
					bind:value={question}
					rows="2"
					maxlength="400"
					readonly={draftId !== null}
					placeholder={app.l(kind.question_placeholder, m.reading_question_placeholder())}
				></textarea>
			</label>

			<HoldToReveal
				label={app.kt(kind, 'reveal', m.reading_reveal())}
				hint={m.reading_hold_to_ask()}
				disabled={!complete || turnedDown}
				onFire={ask}
			/>

			<p class="cost-note">
				{m.reading_one_credit()}
				{#if kind.refusals?.length && !ofDraw}<br />{m.reading_refusal_counts()}{/if}
			</p>
			{#if turnedDown && data.from}
				<div class="failure" role="alert">{@render refusal()}</div>
				<a class="r-btn r-btn-ghost" href={freshHref(data.from)}>{anew(0)}</a>
			{/if}
			{#if failure}<p class="failure" role="alert">{failure}</p>{/if}
			{#if photosProblem === 'gone'}
				<p class="failure" role="alert">
					{app.t('photos_gone', one ? m.reading_photo_gone() : m.reading_photos_gone())}
				</p>
			{:else if photosProblem}
				<p class="failure" role="alert">
					{app.t('photos_failed', one ? m.reading_photo_failed() : m.reading_photos_failed())}
				</p>
				<button class="r-btn r-btn-ghost" onclick={() => (fetchAttempt += 1)}>
					{m.reading_photos_retry()}
				</button>
			{/if}
			{#if data.from}
				<a class="r-btn-quiet back-link" href={backHref}>{m.reading_back()}</a>
			{:else if ofDraw}
				<button class="r-btn-quiet" onclick={() => (step = 'draw')}>
					{app.kt(kind, 'drawn_back', m.reading_drawn_back())}
				</button>
			{:else}
				<button class="r-btn-quiet" onclick={() => (step = 'review')}
					>{one ? m.reading_back_to_photo() : m.reading_back_to_photos()}</button
				>
			{/if}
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
	button.back {
		padding: 0;
		border: none;
		background: none;
		font-family: inherit;
		cursor: pointer;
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

	.ways {
		display: grid;
		gap: 0.75rem;
	}
	@media (min-width: 640px) {
		.ways {
			grid-template-columns: 1fr 1fr;
		}
	}
	.way {
		display: flex;
		flex-direction: column;
		gap: 0.375rem;
		padding: 1.25rem;
		border: 1.5px solid var(--r-ink-16);
		border-radius: var(--r-radius-card);
		background: var(--r-raised);
		color: var(--r-ink);
		font-family: var(--r-font-body);
		text-align: left;
		cursor: pointer;
		transition: border-color 0.15s ease;
	}
	.way:hover {
		border-color: var(--r-accent);
	}
	.way strong {
		font-size: 1.1875rem;
	}
	.way span {
		font-size: 0.875rem;
		line-height: 1.5;
		color: var(--r-ink-60);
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
	.steps .told {
		gap: 0.75rem;
	}
	.steps .told p {
		margin: 0;
		font-size: 0.875rem;
		line-height: 1.5;
	}
	.steps .told .dot {
		width: 1.375rem;
		height: 1.375rem;
		font-size: 0.75rem;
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
	.thumb.whole img {
		object-fit: contain;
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
	/* A freely cut photo has no shape of its own to show: all of it counts, so all of it
	   is seen. */
	.review-shot.whole img {
		object-fit: contain;
		background: var(--r-ink-12);
	}
	.review-grid.one .review-shot.whole img {
		aspect-ratio: auto;
		max-height: min(60vh, 34rem);
	}
	.review-shot.poor {
		border-color: var(--r-accent-50);
	}
	.review-shot.poor figcaption {
		background: var(--r-accent-soft);
	}
	.notice {
		margin: -0.25rem 0 1rem;
	}
	.notice.after {
		margin: 1rem 0 0;
	}
	.notice p,
	.failure p {
		margin: 0;
	}
	.notice p + p,
	.failure p + p {
		margin-top: 0.375rem;
	}
	.refusal-title {
		font-weight: 600;
	}
	.refusal-seen {
		font-size: 0.75rem;
		opacity: 0.85;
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
	.question textarea:read-only {
		border-style: dashed;
		color: var(--r-on-dark-60);
	}
	.question textarea::placeholder {
		color: color-mix(in srgb, var(--r-on-dark) 30%, transparent);
	}
	/* What it costs is said before it is spent, so it has to be readable. */
	.cost-note {
		margin: 0;
		font-size: 0.75rem;
		color: var(--r-on-dark-60);
	}
	.failure {
		margin: 0;
		font-size: 0.75rem;
		color: var(--r-accent-light);
	}
	.back-link {
		text-decoration: none;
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
