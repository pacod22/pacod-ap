/**
 * The reading app's API client (a reading agent: ui_kind 'reading').
 *
 * Everything a reading needs, in the order it needs it:
 *   fetchSpec       GET    /api/v1/reading-spec                the agent's kinds, slots, texts, look
 *   createReading   POST   /api/v1/readings                    multipart upload
 *   streamReading   POST   /api/v1/readings/{id}/interpret     SSE: stage → result → done
 *   fetchReading    GET    /api/v1/readings/{id}
 *   fetchPhotos     GET    /api/v1/readings/{id}/photos/{slot} its photos, to read them again
 *   listReadings    GET    /api/v1/readings                    the archive
 *   deleteReading   DELETE /api/v1/readings/{id}
 *   generateAudio   POST   /api/v1/readings/{id}/audio
 *   shareReading    POST   /api/v1/readings/{id}/share
 *   fetchPublicReading  GET /api/v1/public/readings/{slug}     no auth
 *
 * What a reading is about (its kinds, their photo slots, the guide, the waiting
 * screen's lines, the themes, the persona's texts and the look) is the agent's
 * reading spec (pacod-api app/readings/spec.py); nothing here names a kind.
 *
 * The SSE reader is a deliberate near-copy of `features/chat/index.ts` rather
 * than a shared abstraction: the two streams carry different events and have
 * different failure semantics, and merging them would mean one generic parser
 * that neither caller can read.
 */

/** A kind's id, as the agent's spec names it. */
export type ReadingKind = string;
export type ReadingStatus = 'draft' | 'processing' | 'ready' | 'failed';

/** `{language: text}`; a missing language falls back to English, then any. */
export type Localized = Record<string, string>;

export interface SlotSpec {
	/** Stored with the photo (reading_photos.label). */
	label: string;
	title: Localized;
	hint: Localized;
	/** The camera's overlay, and whether it takes the photo by itself. */
	capture: { guide: 'circle' | 'hand' | 'none'; auto: 'none' | 'skin' };
	crop: 'round' | 'square' | 'free';
}

export interface KindSpec {
	id: string;
	label: Localized;
	subtitle: Localized;
	/** Trusted deployment data, shown as an image (never inlined). */
	icon_svg: string;
	slots: SlotSpec[];
	guide: { svg: string; caption: Localized; good: Localized; bad: Localized };
	question_placeholder: Localized;
	opening: Localized;
	stages: [number, Localized][];
	texts: Record<string, Localized>;
}

export interface ThemeSpec {
	key: string;
	label: Localized;
	color: string;
}

export interface LookSpec {
	palette: Record<string, string>;
	fonts: { css_url: string; display: string; body: string; hand: string };
}

/** The spec as a browser gets it (the server drops the prompts). */
export interface ReadingSpec {
	languages: string[];
	kinds: KindSpec[];
	themes: ThemeSpec[];
	messages: Record<string, Localized>;
	already_read: Localized;
	texts: Record<string, Localized>;
	look: LookSpec;
}

/** GET /api/v1/reading-spec. */
export interface ReadingSpecInfo {
	profile_id: string;
	spec: ReadingSpec | null;
	max_photos: number;
	max_upload_mb: number;
	tts_enabled: boolean;
	share_enabled: boolean;
}

export function localized(
	texts: Localized | null | undefined,
	locale: string,
	fallback = ''
): string {
	if (!texts) return fallback;
	return texts[locale] || texts.en || Object.values(texts)[0] || fallback;
}

/** `{name}` placeholders filled in, for spec texts that carry them. */
export function fill(text: string, params?: Record<string, string | number>): string {
	if (!params) return text;
	return text.replace(/\{(\w+)\}/g, (all, name: string) =>
		name in params ? String(params[name]) : all
	);
}

/** The kind with this id, if the spec has it. */
export function kindOf(spec: ReadingSpec | null | undefined, id: string): KindSpec | undefined {
	return spec?.kinds.find((k) => k.id === id);
}

/** An inline SVG from the spec as an image URL: shown with <img>, so it cannot run script. */
export function svgDataUrl(svg: string): string {
	return svg ? `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}` : '';
}

/**
 * The CSS custom properties of an agent's look, as a style attribute: its palette
 * plus the three font families. The values were checked by the server (no `;`,
 * braces or quotes), so they cannot break out of the declaration.
 */
// The server validates the look (app/readings/spec.py); these mirror its rules so a
// value that could end the declaration or the style attribute never reaches one.
const CSS_VAR = /^--[a-z0-9-]{1,64}$/;
const CSS_VALUE = /^[^;{}<>"'\\]{1,128}$/;
const FONT_NAME = /^[A-Za-z0-9 _-]{1,64}$/;

export function lookStyle(look: LookSpec | null | undefined): string {
	if (!look) return '';
	const decls = Object.entries(look.palette ?? {})
		.filter(([k, v]) => CSS_VAR.test(k) && CSS_VALUE.test(v))
		.map(([k, v]) => `${k}: ${v}`);
	const family = (name: string, fallback: string) =>
		FONT_NAME.test(name) ? `'${name}', ${fallback}` : '';
	const fonts: [string, string][] = [
		['--r-font-display', family(look.fonts?.display ?? '', 'Georgia, serif')],
		['--r-font-body', family(look.fonts?.body ?? '', 'system-ui, sans-serif')],
		['--r-font-hand', family(look.fonts?.hand ?? '', 'cursive')]
	];
	for (const [k, v] of fonts) if (v) decls.push(`${k}: ${v}`);
	return decls.join('; ');
}

export interface PhotoQuality {
	sharpness: number;
	brightness: number;
	ok: boolean;
	/** '', 'blurred', 'too_dark' or 'too_bright' — the reason for a retake. */
	hint: string;
}

export interface ReadingPhoto {
	slot: number;
	label: string | null;
	width: number;
	height: number;
	quality: PhotoQuality | null;
}

/** A box is normalised 0..1 against the photo it belongs to, so the SVG overlay
 *  works at any rendered size. Optional: the reader omits it when it cannot
 *  honestly localise a symbol. */
export interface SymbolBox {
	x: number;
	y: number;
	w: number;
	h: number;
}

export interface ReadingSymbol {
	name: string;
	meaning: string;
	photo_index: number;
	box?: SymbolBox;
}

export interface ReadingTheme {
	/** One of the spec's theme keys. */
	key: string;
	score: number;
	line: string;
}

export interface ReadingTimelinePoint {
	when: string;
	label: string;
}

export interface ReadingResult {
	title: string;
	narrative: string[];
	symbols: ReadingSymbol[];
	themes: ReadingTheme[];
	timeline: ReadingTimelinePoint[];
	closing_line: string;
}

export interface Reading {
	id: string;
	profile_id: string;
	kind: ReadingKind;
	status: ReadingStatus;
	language: string;
	question: string | null;
	title: string | null;
	result: ReadingResult | null;
	photos: ReadingPhoto[];
	audio_status: string | null;
	share_slug: string | null;
	created_at: string;
	completed_at: string | null;
	error: string | null;
}

export interface PublicReading {
	kind: ReadingKind;
	language: string;
	title: string | null;
	result: ReadingResult | null;
	has_audio: boolean;
	created_at: string;
	/** The kind's label in the reading's language, and the agent's themes and look. */
	kind_label: string | null;
	themes: { key: string; label: string; color: string }[];
	look: LookSpec | null;
	/** The agent's UI texts (spec `texts`, then the kind's) in the reading's language. */
	texts?: Record<string, string>;
}

export class ReadingError extends Error {
	constructor(
		message: string,
		public code: string = 'unknown_error',
		public httpStatus?: number
	) {
		super(message);
		this.name = 'ReadingError';
	}
}

async function failure(res: Response): Promise<ReadingError> {
	const body = await res.json().catch(() => null);
	const detail = body?.detail;
	if (detail && typeof detail === 'object') {
		return new ReadingError(
			detail.message ?? `Request failed (${res.status})`,
			detail.code,
			res.status
		);
	}
	return new ReadingError(
		typeof detail === 'string' ? detail : `Request failed (${res.status})`,
		'unknown_error',
		res.status
	);
}

// ---------------------------------------------------------------------------
// The agent's spec
// ---------------------------------------------------------------------------

export async function fetchSpec(
	profileId: string,
	agentVariant: 'prod' | 'dev' = 'prod',
	fetchFn: typeof fetch = fetch
): Promise<ReadingSpecInfo> {
	const q = new URLSearchParams({ profile_id: profileId });
	if (agentVariant === 'dev') q.set('agent_variant', 'dev');
	const res = await fetchFn(`/api/v1/reading-spec?${q}`, { credentials: 'same-origin' });
	if (!res.ok) throw await failure(res);
	return (await res.json()) as ReadingSpecInfo;
}

// ---------------------------------------------------------------------------
// Upload
// ---------------------------------------------------------------------------

export interface CreateReadingInput {
	kind: ReadingKind;
	profileId?: string | null;
	language: string;
	question?: string | null;
	photos: Blob[];
	/** Agent-editor variant; 'dev' (admins only) runs the dev deployment. */
	agentVariant?: 'prod' | 'dev';
}

/**
 * Upload the photos and open a draft reading.
 *
 * Uses raw `fetch` with FormData on purpose — `ApiClient.request()` forces
 * `Content-Type: application/json`, which destroys the multipart boundary.
 */
export async function createReading(input: CreateReadingInput): Promise<Reading> {
	const form = new FormData();
	form.append('kind', input.kind);
	form.append('language', input.language);
	if (input.profileId) form.append('profile_id', input.profileId);
	if (input.question) form.append('question', input.question);
	if (input.agentVariant === 'dev') form.append('agent_variant', 'dev');
	input.photos.forEach((blob, i) => form.append('files', blob, `${i}.jpg`));

	const res = await fetch('/api/v1/readings', {
		method: 'POST',
		body: form,
		credentials: 'same-origin'
	});
	if (!res.ok) throw await failure(res);
	return (await res.json()) as Reading;
}

// ---------------------------------------------------------------------------
// Interpret (SSE)
// ---------------------------------------------------------------------------

export interface StageEvent {
	type: 'stage';
	pct: number;
	line: string;
}

export interface ResultEvent {
	type: 'result';
	id: string;
	result: ReadingResult;
}

export interface DoneEvent {
	type: 'done';
	id: string;
	tokens?: number;
	cost_usd?: number;
	cached?: boolean;
}

export interface ReadingErrorEvent {
	type: 'error';
	code: string;
	message: string;
}

export type ReadingEvent = StageEvent | ResultEvent | DoneEvent | ReadingErrorEvent;

/** Run the reading, calling `onEvent` for each server event. Resolves on `done`. */
export async function streamReading(
	readingId: string,
	onEvent: (event: ReadingEvent) => void,
	signal?: AbortSignal
): Promise<void> {
	let res: Response;
	try {
		res = await fetch(`/api/v1/readings/${readingId}/interpret`, {
			method: 'POST',
			headers: { Accept: 'text/event-stream' },
			credentials: 'same-origin',
			signal
		});
	} catch (e) {
		if ((e as Error)?.name === 'AbortError') throw e;
		throw new ReadingError((e as Error)?.message ?? 'Network error', 'network_error');
	}
	if (!res.ok) throw await failure(res);

	const reader = res.body!.getReader();
	const decoder = new TextDecoder();
	let buffer = '';

	for (;;) {
		const { done, value } = await reader.read();
		if (done) break;
		buffer += decoder.decode(value, { stream: true });
		buffer = buffer.replace(/\r\n/g, '\n');

		const parts = buffer.split('\n\n');
		buffer = parts.pop() ?? '';

		for (const part of parts) {
			let eventType = '';
			let dataStr = '';
			for (const line of part.split('\n')) {
				if (line.startsWith('event: ')) eventType = line.slice(7).trim();
				else if (line.startsWith('data: ')) dataStr = line.slice(6).trim();
			}
			if (!eventType || !dataStr) continue;

			let payload: Record<string, unknown>;
			try {
				payload = JSON.parse(dataStr);
			} catch {
				continue;
			}
			const event = { type: eventType, ...payload } as ReadingEvent;
			onEvent(event);

			if (eventType === 'error') {
				const ev = event as ReadingErrorEvent;
				throw new ReadingError(ev.message, ev.code);
			}
			if (eventType === 'done') return;
		}
	}
}

// ---------------------------------------------------------------------------
// Read / archive / delete
// ---------------------------------------------------------------------------

export async function fetchReading(id: string): Promise<Reading> {
	const res = await fetch(`/api/v1/readings/${id}`, { credentials: 'same-origin' });
	if (!res.ok) throw await failure(res);
	return (await res.json()) as Reading;
}

export async function listReadings(limit = 50): Promise<Reading[]> {
	const res = await fetch(`/api/v1/readings?limit=${limit}`, { credentials: 'same-origin' });
	if (!res.ok) throw await failure(res);
	return (await res.json()) as Reading[];
}

export async function deleteReading(id: string): Promise<void> {
	const res = await fetch(`/api/v1/readings/${id}`, {
		method: 'DELETE',
		credentials: 'same-origin'
	});
	if (!res.ok && res.status !== 204) throw await failure(res);
}

export function photoUrl(readingId: string, slot: number): string {
	return `/api/v1/readings/${readingId}/photos/${slot}`;
}

// ---------------------------------------------------------------------------
// Reading the photos again
// ---------------------------------------------------------------------------

/**
 * Where a reading's own photos are sent to the agent once more, or null when there
 * is nothing to send, they are being read right now, or the visitor no longer has
 * the agent or the agent no longer has the kind.
 *
 * The agent is named in the link because the layout would otherwise pick its
 * default one. `spec` is `agent`'s, so it says nothing about another agent's kinds.
 */
export function rereadHref(
	reading: Pick<Reading, 'id' | 'kind' | 'profile_id' | 'status' | 'photos'>,
	visitor: {
		agents: { id: string }[];
		agent: { id: string } | null;
		spec: ReadingSpec | null;
	}
): string | null {
	if (reading.status === 'processing' || !reading.photos.length) return null;
	if (!visitor.agents.some((a) => a.id === reading.profile_id)) return null;
	if (visitor.agent?.id === reading.profile_id && !kindOf(visitor.spec, reading.kind)) return null;
	const q = new URLSearchParams({ from: reading.id, agent: reading.profile_id });
	return `/read/${encodeURIComponent(reading.kind)}?${q}`;
}

/** A reading's stored photos in slot order. A photo that is gone fails with status 404. */
export async function fetchPhotos(
	reading: Pick<Reading, 'id' | 'photos'>,
	signal?: AbortSignal
): Promise<Blob[]> {
	const slots = reading.photos.map((p) => p.slot).sort((a, b) => a - b);
	return Promise.all(
		slots.map(async (slot) => {
			const res = await fetch(photoUrl(reading.id, slot), { credentials: 'same-origin', signal });
			if (!res.ok) throw await failure(res);
			return res.blob();
		})
	);
}

// ---------------------------------------------------------------------------
// Audio
// ---------------------------------------------------------------------------

/**
 * Ask the server to speak the reading.
 *
 * Returns false when the server has no voice available (503 `tts_unavailable`),
 * which is the caller's signal to fall back to the browser's own speech
 * synthesis rather than to show an error — the button must always do something.
 */
export async function generateAudio(id: string): Promise<boolean> {
	const res = await fetch(`/api/v1/readings/${id}/audio`, {
		method: 'POST',
		credentials: 'same-origin'
	});
	if (res.ok) return true;
	if (res.status === 503) return false;
	throw await failure(res);
}

export function audioUrl(readingId: string): string {
	return `/api/v1/readings/${readingId}/audio`;
}

// ---------------------------------------------------------------------------
// Sharing
// ---------------------------------------------------------------------------

export interface ShareInfo {
	share_slug: string;
	url_path: string;
}

export async function shareReading(id: string): Promise<ShareInfo> {
	const res = await fetch(`/api/v1/readings/${id}/share`, {
		method: 'POST',
		credentials: 'same-origin'
	});
	if (!res.ok) throw await failure(res);
	return (await res.json()) as ShareInfo;
}

export async function unshareReading(id: string): Promise<void> {
	const res = await fetch(`/api/v1/readings/${id}/share`, {
		method: 'DELETE',
		credentials: 'same-origin'
	});
	if (!res.ok && res.status !== 204) throw await failure(res);
}

export async function fetchPublicReading(slug: string): Promise<PublicReading> {
	const res = await fetch(`/api/v1/public/readings/${slug}`, { credentials: 'omit' });
	if (!res.ok) throw await failure(res);
	return (await res.json()) as PublicReading;
}

export function publicPhotoUrl(slug: string): string {
	return `/api/v1/public/readings/${slug}/photo`;
}

export function publicAudioUrl(slug: string): string {
	return `/api/v1/public/readings/${slug}/audio`;
}
