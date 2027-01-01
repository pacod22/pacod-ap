/**
 * The reading app's API client (a reading agent: ui_kind 'reading').
 *
 * Everything a reading needs, in the order it needs it:
 *   fetchSpec       GET    /api/v1/reading-spec                the agent's kinds, slots, texts, look
 *   createReading   POST   /api/v1/readings                    multipart upload (photos, or a draw)
 *   streamReading   POST   /api/v1/readings/{id}/interpret     SSE: stage → result → done
 *   fetchReading    GET    /api/v1/readings/{id}
 *   fetchPhotos     GET    /api/v1/readings/{id}/photos/{slot} its photos, to read them again
 *   listReadings    GET    /api/v1/readings                    the archive
 *   deleteReading   DELETE /api/v1/readings/{id}
 *   generateAudio   POST   /api/v1/readings/{id}/audio
 *   shareReading    POST   /api/v1/readings/{id}/share
 *   fetchPublicReading  GET /api/v1/public/readings/{slug}     no auth
 *   fetchLibrary    GET    /api/v1/reading-library/{lib}       the agent's library: its entries' heads
 *   fetchEntry      GET    /api/v1/reading-library/{lib}/{entry}  an entry of the agent's library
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
	capture: {
		guide: 'circle' | 'hand' | 'layout' | 'none';
		auto: 'none' | 'skin';
		/** 'detail': check the photo here (quality.ts) before it is sent and paid for. */
		quality?: 'none' | 'detail';
		/** 'first': a file is offered before the camera (beside it on a phone). */
		upload?: 'fallback' | 'first';
	};
	crop: 'round' | 'square' | 'free';
}

/** A place in the photo, as fractions of a frame with the layout's aspect. */
export interface PositionSpec {
	id: string;
	label: Localized;
	x: number;
	y: number;
	w: number;
	h: number;
}

export interface LayoutSpec {
	/** Width / height. */
	aspect: number;
	/** In the order things are laid down: that is how they are numbered. */
	positions: PositionSpec[];
}

/** The frame of a library: the entries themselves come from `/reading-library`. */
export interface LibrarySpec {
	id: string;
	label: Localized;
	intro: Localized;
	groups: { id: string; label: Localized }[];
	sections: { key: string; label: Localized }[];
	/** The sections for a thing that lies the right way up, and upside down. */
	upright: string | null;
	reversed: string | null;
}

/** The kind's library as a deck to draw from on the screen, instead of a photo (draw.ts). */
export interface DrawSpec {
	intro: Localized;
	/** What every entry looks like from behind; '' → a plain back. */
	back_svg: string;
	/** Width / height of one thing. */
	aspect: number;
	/** The share of the deck that lies upside down, 0..1. */
	reversed: number;
}

export interface KindSpec {
	id: string;
	label: Localized;
	subtitle: Localized;
	/** Trusted deployment data, shown as an image (never inlined). */
	icon_svg: string;
	slots: SlotSpec[];
	guide: {
		svg: string;
		caption: Localized;
		good: Localized;
		bad: Localized;
		/** What to do before the photo, in order; empty → the slots are listed instead. */
		steps?: Localized[];
	};
	question_placeholder: Localized;
	opening: Localized;
	stages: [number, Localized][];
	texts: Record<string, Localized>;
	/** Where things must lie in the photo. */
	layout?: LayoutSpec | null;
	/** Why a photo may be turned down, in the persona's words; any → it may be. */
	refusals?: { key: string; text: Localized }[];
	/** The id of the library its symbols are entries of. */
	library?: string | null;
	/** Set → it can be drawn on the screen as well as photographed. */
	draw?: DrawSpec | null;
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
	libraries?: LibrarySpec[];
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
	/** The place it lies at (the kind's layout), the library entry it is, and whether it
	 *  lies upside down. Only of a kind that has a layout or a library. */
	position?: string;
	/** That place's name when it was read, where the kind's layout has other places since:
	 *  the reading's text speaks of the old ones. The API does not write it; whoever
	 *  changes a layout adds it to the stored readings. */
	place?: Localized;
	entry?: string;
	reversed?: boolean;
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

/** One thing of a draw: which entry of the library lies at which place, and which way up. */
export interface DrawnThing {
	position: string;
	entry: string;
	reversed: boolean;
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
	/** Why the photo was turned down (a `failed` reading): the key of one of the kind's
	 *  refusals ('' when none fits) and what the reader saw. */
	refusal?: { reason: string; detail: string } | null;
	/** Set on a reading that was drawn on the screen; its photo is a picture of the draw. */
	drawn?: DrawnThing[] | null;
}

export interface LibraryEntryHead {
	id: string;
	group: string | null;
	name: Localized;
	image: string;
	keywords: Localized;
}

export interface LibraryEntry extends LibraryEntryHead {
	/** By the key of the library's sections. */
	texts: Record<string, Localized>;
}

/** GET /api/v1/reading-library/{library}. */
export interface LibraryInfo {
	profile_id: string;
	library: LibrarySpec;
	entries: LibraryEntryHead[];
}

/** GET /api/v1/reading-library/{library}/{entry}. */
export interface LibraryEntryInfo {
	profile_id: string;
	library: LibrarySpec;
	entry: LibraryEntry;
}

export interface PublicReading {
	kind: ReadingKind;
	language: string;
	title: string | null;
	result: ReadingResult | null;
	has_audio: boolean;
	created_at: string;
	/** Drawn on the screen, so its photo is a picture of the draw. */
	drawn?: boolean;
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
		public httpStatus?: number,
		/** Of a photo that was turned down (`photo_refused`): what the reader saw. */
		public detail: string = ''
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
	/** What was drawn on the screen; `photos` is then the one picture of it (compose.ts). */
	drawn?: DrawnThing[] | null;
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
	if (input.drawn) form.append('drawn', JSON.stringify(input.drawn));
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
	/** Only with `photo_refused`. */
	reason?: string;
	detail?: string;
}

/** The code of the error a photo that was turned down ends in. */
export const PHOTO_REFUSED = 'photo_refused';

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
				throw new ReadingError(ev.message, ev.code, undefined, ev.detail);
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
 * is nothing to send, they are being read right now, they were turned down (they would
 * be again: `freshHref`), or the visitor no longer has the agent or the agent no longer
 * has the kind.
 *
 * The agent is named in the link because the layout would otherwise pick its
 * default one. `spec` is `agent`'s, so it says nothing about another agent's kinds.
 */
export function rereadHref(
	reading: Pick<Reading, 'id' | 'kind' | 'profile_id' | 'status' | 'photos' | 'refusal'>,
	visitor: {
		agents: { id: string }[];
		agent: { id: string } | null;
		spec: ReadingSpec | null;
	}
): string | null {
	if (reading.status === 'processing' || !reading.photos.length || reading.refusal) return null;
	if (!visitor.agents.some((a) => a.id === reading.profile_id)) return null;
	if (visitor.agent?.id === reading.profile_id && !kindOf(visitor.spec, reading.kind)) return null;
	const q = new URLSearchParams({ from: reading.id, agent: reading.profile_id });
	return `/read/${encodeURIComponent(reading.kind)}?${q}`;
}

/** Where a new photo of the same kind is taken, with the same agent. */
export function freshHref(reading: Pick<Reading, 'kind' | 'profile_id'>): string {
	const q = new URLSearchParams({ agent: reading.profile_id });
	return `/read/${encodeURIComponent(reading.kind)}?${q}`;
}

/** What the person is told about a photo that was turned down: the persona's words for
 *  the reason, else `fallback`. */
export function refusalText(
	kind: KindSpec | undefined,
	reason: string,
	locale: string,
	fallback: string
): string {
	const refusal = kind?.refusals?.find((r) => r.key === reason);
	return localized(refusal?.text, locale, fallback);
}

/** The name of the place a symbol lies at: the reading's own before the layout's. */
export function placeName(
	symbol: Pick<ReadingSymbol, 'position' | 'place'>,
	layout: Pick<LayoutSpec, 'positions'> | null | undefined
): Localized | undefined {
	return symbol.place ?? layout?.positions.find((p) => p.id === symbol.position)?.label;
}

/** The number that place has in the layout; 0 for none, and for one of an earlier layout. */
export function placeNumber(
	symbol: Pick<ReadingSymbol, 'position' | 'place'>,
	layout: Pick<LayoutSpec, 'positions'> | null | undefined
): number {
	if (symbol.place || !layout) return 0;
	return layout.positions.findIndex((p) => p.id === symbol.position) + 1;
}

// ---------------------------------------------------------------------------
// The agent's library
// ---------------------------------------------------------------------------

export function libraryOf(
	spec: ReadingSpec | null | undefined,
	id: string | null | undefined
): LibrarySpec | undefined {
	return id ? spec?.libraries?.find((l) => l.id === id) : undefined;
}

/** The library's page, or one of its entries'. `agent` is named as in `rereadHref`, and an
 *  agent-editor test link stays with the dev deployment. */
export function libraryHref(
	library: string,
	entry?: string | null,
	agent?: string | null,
	variant?: 'prod' | 'dev'
): string {
	const path = [library, entry].filter((p) => !!p).map((p) => encodeURIComponent(p!));
	const q = new URLSearchParams();
	if (agent) q.set('agent', agent);
	if (variant === 'dev') q.set('agent_variant', variant);
	return `/library/${path.join('/')}${q.size ? `?${q}` : ''}`;
}

/** The entries whose name has every word of `query`, in any language: a name is looked up
 *  as it is printed on the thing as well. Case and accents do not matter. */
export function searchEntries<T extends Pick<LibraryEntryHead, 'name'>>(
	entries: T[],
	query: string
): T[] {
	const plain = (s: string) => s.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '');
	const words = plain(query).split(/\s+/).filter(Boolean);
	if (!words.length) return entries;
	return entries.filter((e) =>
		Object.values(e.name).some((name) => words.every((w) => plain(name).includes(w)))
	);
}

/**
 * A library's sections in the order an entry shows them. With `reversed` known (the entry
 * was opened from a reading) the section for the way it lay comes first; what it means the
 * other way round goes last. An entry has no text for a section → the section is left out.
 */
export function entrySections(
	library: LibrarySpec,
	entry: Pick<LibraryEntry, 'texts'>,
	reversed?: boolean | null
): { key: string; label: Localized; text: Localized; lay: boolean }[] {
	const [lay, other] =
		reversed === undefined || reversed === null
			? [null, null]
			: reversed
				? [library.reversed, library.upright]
				: [library.upright, library.reversed];
	const rank = (key: string) => (key === lay ? 0 : key === other ? 2 : 1);
	return library.sections
		.filter((s) => entry.texts[s.key] && Object.keys(entry.texts[s.key]).length)
		.map((s, i) => ({ s, i }))
		.sort((a, b) => rank(a.s.key) - rank(b.s.key) || a.i - b.i)
		.map(({ s }) => ({ ...s, text: entry.texts[s.key], lay: s.key === lay }));
}

/** Every entry of a library without its texts: what a deck is made of. */
export async function fetchLibrary(
	library: string,
	agent: { profileId: string; variant?: 'prod' | 'dev' },
	signal?: AbortSignal
): Promise<LibraryInfo> {
	const q = new URLSearchParams({ profile_id: agent.profileId });
	if (agent.variant === 'dev') q.set('agent_variant', agent.variant);
	const res = await fetch(`/api/v1/reading-library/${encodeURIComponent(library)}?${q}`, {
		credentials: 'same-origin',
		signal
	});
	if (!res.ok) throw await failure(res);
	return (await res.json()) as LibraryInfo;
}

export async function fetchEntry(
	library: string,
	entry: string,
	agent: { profileId: string; variant?: 'prod' | 'dev' },
	signal?: AbortSignal
): Promise<LibraryEntryInfo> {
	const q = new URLSearchParams({ profile_id: agent.profileId });
	if (agent.variant === 'dev') q.set('agent_variant', agent.variant);
	const res = await fetch(
		`/api/v1/reading-library/${encodeURIComponent(library)}/${encodeURIComponent(entry)}?${q}`,
		{ credentials: 'same-origin', signal }
	);
	if (!res.ok) throw await failure(res);
	return (await res.json()) as LibraryEntryInfo;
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
