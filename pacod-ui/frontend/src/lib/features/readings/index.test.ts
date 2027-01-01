import { afterEach, describe, expect, it, vi } from 'vitest';
import {
	createReading,
	entrySections,
	fetchEntry,
	fetchLibrary,
	fetchPhotos,
	fill,
	freshHref,
	kindOf,
	libraryHref,
	libraryOf,
	localized,
	lookStyle,
	PHOTO_REFUSED,
	placeName,
	placeNumber,
	ReadingError,
	refusalText,
	rereadHref,
	searchEntries,
	streamReading,
	svgDataUrl,
	type KindSpec,
	type LibraryEntryHead,
	type LibrarySpec,
	type ReadingPhoto,
	type ReadingSpec,
	type ReadingStatus
} from './index';

describe('localized', () => {
	it('prefers the locale, then English, then any language, then the fallback', () => {
		expect(localized({ en: 'Leaf', de: 'Blatt' }, 'de')).toBe('Blatt');
		expect(localized({ en: 'Leaf', de: 'Blatt' }, 'bg')).toBe('Leaf');
		expect(localized({ de: 'Blatt' }, 'bg')).toBe('Blatt');
		expect(localized(null, 'en', 'fallback')).toBe('fallback');
	});
});

describe('fill', () => {
	it('fills known placeholders and leaves unknown ones as they are', () => {
		expect(fill('{n} of {total} · {other}', { n: 1, total: 3 })).toBe('1 of 3 · {other}');
		expect(fill('no params')).toBe('no params');
	});
});

describe('kindOf', () => {
	it('finds a kind by id', () => {
		const spec = { kinds: [{ id: 'leaf' }, { id: 'stone' }] } as unknown as ReadingSpec;
		expect(kindOf(spec, 'stone')?.id).toBe('stone');
		expect(kindOf(spec, 'shell')).toBeUndefined();
		expect(kindOf(null, 'leaf')).toBeUndefined();
	});
});

describe('svgDataUrl', () => {
	it('encodes the markup into an image URL, never markup', () => {
		const url = svgDataUrl('<svg xmlns="http://www.w3.org/2000/svg"><circle r="4"/></svg>');
		expect(url.startsWith('data:image/svg+xml;charset=utf-8,')).toBe(true);
		expect(url).not.toContain('<');
		expect(svgDataUrl('')).toBe('');
	});
});

describe('lookStyle', () => {
	it('turns the palette and fonts into CSS variables', () => {
		const style = lookStyle({
			palette: { '--r-ink': '#1f2a1f', '--r-paper': '#f4f1e8' },
			fonts: { css_url: '', display: 'Some Serif', body: '', hand: '' }
		});
		expect(style).toBe(
			"--r-ink: #1f2a1f; --r-paper: #f4f1e8; --r-font-display: 'Some Serif', Georgia, serif"
		);
	});

	it('drops anything that could end the declaration or the attribute', () => {
		const style = lookStyle({
			palette: {
				'--r-ink': 'red; background: url(x)',
				'--r-paper': '"><script>',
				'not-a-var': 'red',
				'--r-ok': '#5d7f5a'
			},
			fonts: { css_url: '', display: "x'; color: red", body: '', hand: '' }
		});
		expect(style).toBe('--r-ok: #5d7f5a');
	});

	it('is empty without a look', () => {
		expect(lookStyle(null)).toBe('');
	});
});

const photo = (slot: number): ReadingPhoto => ({
	slot,
	label: null,
	width: 10,
	height: 10,
	quality: null
});

describe('placeName', () => {
	const layout = {
		positions: [{ id: 'left', label: { en: 'Root' }, x: 0, y: 0, w: 0.3, h: 0.3 }]
	};

	it('is the name in the layout', () => {
		expect(placeName({ position: 'left' }, layout)).toEqual({ en: 'Root' });
	});

	it("is the reading's own where it has one: the layout may have changed since", () => {
		const place = { en: 'Seed', de: 'Samen' };
		expect(placeName({ position: 'left', place }, layout)).toBe(place);
		expect(placeName({ position: 'gone', place }, layout)).toBe(place);
	});

	it('is nothing for a place nobody knows', () => {
		expect(placeName({ position: 'gone' }, layout)).toBeUndefined();
		expect(placeName({}, layout)).toBeUndefined();
		expect(placeName({ position: 'left' }, null)).toBeUndefined();
	});

	it("has the layout's number, and none of an earlier layout", () => {
		expect(placeNumber({ position: 'left' }, layout)).toBe(1);
		expect(placeNumber({ position: 'left', place: { en: 'Seed' } }, layout)).toBe(0);
		expect(placeNumber({ position: 'gone' }, layout)).toBe(0);
		expect(placeNumber({ position: 'left' }, null)).toBe(0);
	});
});

describe('rereadHref', () => {
	const spec = { kinds: [{ id: 'leaf' }] } as unknown as ReadingSpec;
	const visitor = { agents: [{ id: 'garden' }, { id: 'other' }], agent: { id: 'garden' }, spec };
	const reading = {
		id: 'r1',
		kind: 'leaf',
		profile_id: 'garden',
		status: 'ready' as ReadingStatus,
		photos: [photo(0)]
	};

	it('leads to the question step of the same kind, with the same agent', () => {
		for (const status of ['ready', 'failed', 'draft'] as const) {
			expect(rereadHref({ ...reading, status }, visitor)).toBe('/read/leaf?from=r1&agent=garden');
		}
	});

	it('is null while the photos are being read, and without any', () => {
		expect(rereadHref({ ...reading, status: 'processing' }, visitor)).toBeNull();
		expect(rereadHref({ ...reading, photos: [] }, visitor)).toBeNull();
	});

	it('is null without the agent, or once the agent has dropped the kind', () => {
		expect(rereadHref({ ...reading, profile_id: 'gone' }, visitor)).toBeNull();
		expect(rereadHref({ ...reading, kind: 'stone' }, visitor)).toBeNull();
		expect(rereadHref(reading, { ...visitor, spec: null })).toBeNull();
	});

	it("does not judge another agent's kinds by the current agent's spec", () => {
		expect(rereadHref({ ...reading, kind: 'shell', profile_id: 'other' }, visitor)).toBe(
			'/read/shell?from=r1&agent=other'
		);
	});
});

describe('a photo that was turned down', () => {
	afterEach(() => vi.unstubAllGlobals());

	const kind = {
		id: 'pebbles',
		refusals: [{ key: 'layout', text: { en: 'Not in a ring.', de: 'Kein Ring.' } }]
	} as unknown as KindSpec;

	it("is told in the persona's words, else in the app's", () => {
		expect(refusalText(kind, 'layout', 'de', 'x')).toBe('Kein Ring.');
		expect(refusalText(kind, 'layout', 'bg', 'x')).toBe('Not in a ring.');
		expect(refusalText(kind, '', 'en', 'x')).toBe('x');
		expect(refusalText(undefined, 'layout', 'en', 'x')).toBe('x');
	});

	it('is not sent again: a new photo is taken with the same agent', () => {
		const reading = {
			id: 'r1',
			kind: 'pebbles',
			profile_id: 'garden',
			status: 'failed' as ReadingStatus,
			photos: [photo(0)],
			refusal: { reason: 'layout', detail: '' }
		};
		const visitor = {
			agents: [{ id: 'garden' }],
			agent: { id: 'garden' },
			spec: { kinds: [{ id: 'pebbles' }] } as unknown as ReadingSpec
		};
		expect(rereadHref(reading, visitor)).toBeNull();
		expect(rereadHref({ ...reading, refusal: null }, visitor)).not.toBeNull();
		expect(freshHref(reading)).toBe('/read/pebbles?agent=garden');
	});

	it('ends the stream with an error that says why', async () => {
		const events =
			'event: error\ndata: {"type":"error","code":"photo_refused","message":"No.",' +
			'"reason":"layout","detail":"four pebbles"}\n\n';
		vi.stubGlobal(
			'fetch',
			vi.fn(async () => new Response(events, { headers: { 'content-type': 'text/event-stream' } }))
		);
		const error = await streamReading('r1', () => {}).then(
			() => null,
			(e) => e
		);
		expect(error).toBeInstanceOf(ReadingError);
		expect(error).toMatchObject({ code: PHOTO_REFUSED, message: 'No.', detail: 'four pebbles' });
	});
});

describe('the library', () => {
	afterEach(() => vi.unstubAllGlobals());

	const library = {
		id: 'stones',
		sections: ['shows', 'upright', 'reversed', 'garden'].map((key) => ({ key, label: {} })),
		upright: 'upright',
		reversed: 'reversed'
	} as unknown as LibrarySpec;
	const entry = {
		texts: {
			shows: { en: 's' },
			upright: { en: 'u' },
			reversed: { en: 'r' },
			garden: { en: 'g' }
		}
	};
	const keys = (reversed?: boolean) => entrySections(library, entry, reversed).map((s) => s.key);

	it('is found by its id', () => {
		const spec = { libraries: [library] } as unknown as ReadingSpec;
		expect(libraryOf(spec, 'stones')).toBe(library);
		expect(libraryOf(spec, 'shells')).toBeUndefined();
		expect(libraryOf(spec, null)).toBeUndefined();
		expect(libraryOf({ kinds: [] } as unknown as ReadingSpec, 'stones')).toBeUndefined();
	});

	it('has addresses for itself and its entries, with the agent when it is named', () => {
		expect(libraryHref('stones')).toBe('/library/stones');
		expect(libraryHref('stones', 'flat-1')).toBe('/library/stones/flat-1');
		expect(libraryHref('stones', 'flat-1', 'garden')).toBe('/library/stones/flat-1?agent=garden');
		expect(libraryHref('stones', null, 'garden', 'dev')).toBe(
			'/library/stones?agent=garden&agent_variant=dev'
		);
		expect(libraryHref('stones', null, null, 'prod')).toBe('/library/stones');
	});

	it('is searched by name, in any language, whatever the case and the accents', () => {
		const entries: Pick<LibraryEntryHead, 'id' | 'name'>[] = [
			{ id: 'a', name: { en: 'Flat stone', de: 'Flacher Stein' } },
			{ id: 'b', name: { en: 'Round stone', fr: 'Pierre très ronde' } }
		];
		const ids = (query: string) => searchEntries(entries, query).map((e) => e.id);
		expect(ids('')).toEqual(['a', 'b']);
		expect(ids(' STONE flat')).toEqual(['a']);
		expect(ids('stein')).toEqual(['a']);
		expect(ids('tres')).toEqual(['b']);
		expect(ids('flat pierre')).toEqual([]);
	});

	it('shows the sections in order, the way it lay first and the other way last', () => {
		expect(keys()).toEqual(['shows', 'upright', 'reversed', 'garden']);
		expect(keys(false)).toEqual(['upright', 'shows', 'garden', 'reversed']);
		expect(keys(true)).toEqual(['reversed', 'shows', 'garden', 'upright']);
		expect(entrySections(library, entry, true).filter((s) => s.lay)).toHaveLength(1);
		expect(entrySections(library, entry).some((s) => s.lay)).toBe(false);
	});

	it('leaves out a section the entry has no text for', () => {
		const bare = { texts: { shows: { en: 's' }, garden: {} } };
		expect(entrySections(library, bare, true).map((s) => s.key)).toEqual(['shows']);
	});

	it('fetches an entry with the agent it belongs to', async () => {
		const get = vi.fn(async (_url: string) => Response.json({ entry: { id: 'flat-1' } }));
		vi.stubGlobal('fetch', get);
		expect((await fetchEntry('stones', 'flat-1', { profileId: 'garden' })).entry.id).toBe('flat-1');
		expect(get.mock.calls[0][0]).toBe('/api/v1/reading-library/stones/flat-1?profile_id=garden');
	});
});

describe('fetchPhotos', () => {
	afterEach(() => vi.unstubAllGlobals());

	it('returns the photos in slot order, whatever order they are listed in', async () => {
		vi.stubGlobal('fetch', async (url: string) => new Response(url));
		const blobs = await fetchPhotos({ id: 'r1', photos: [photo(2), photo(0), photo(1)] });
		expect(await Promise.all(blobs.map((b) => b.text()))).toEqual([
			'/api/v1/readings/r1/photos/0',
			'/api/v1/readings/r1/photos/1',
			'/api/v1/readings/r1/photos/2'
		]);
	});

	it('fails with status 404 when one of them is gone', async () => {
		vi.stubGlobal('fetch', async (url: string) =>
			url.endsWith('/1')
				? new Response(JSON.stringify({ detail: { code: 'not_found', message: 'No photo' } }), {
						status: 404
					})
				: new Response('jpeg')
		);
		await expect(fetchPhotos({ id: 'r1', photos: [photo(0), photo(1)] })).rejects.toMatchObject({
			name: 'ReadingError',
			code: 'not_found',
			httpStatus: 404
		});
	});
});

describe('a draw', () => {
	const drawn = [{ position: 'left', entry: 'ring', reversed: true }];
	const answer = (body: unknown) =>
		vi.fn<typeof fetch>(async () => new Response(JSON.stringify(body), { status: 200 }));
	afterEach(() => vi.unstubAllGlobals());

	it('is sent beside its picture, and only when there is one', async () => {
		const fetched = answer({ id: 'r1' });
		vi.stubGlobal('fetch', fetched);
		const input = { kind: 'pebbles', language: 'en', photos: [new Blob(['x'])] };
		await createReading({ ...input, drawn });
		await createReading({ ...input, drawn: null });
		const [first, second] = fetched.mock.calls.map(([, init]) => init!.body as FormData);
		expect(JSON.parse(first.get('drawn') as string)).toEqual(drawn);
		expect(first.getAll('files')).toHaveLength(1);
		expect(second.has('drawn')).toBe(false);
	});

	it("is made of the library of the reading's agent", async () => {
		const fetched = answer({ entries: [] });
		vi.stubGlobal('fetch', fetched);
		await fetchLibrary('the shapes', { profileId: 'garden', variant: 'dev' });
		expect(fetched.mock.calls[0][0]).toBe(
			'/api/v1/reading-library/the%20shapes?profile_id=garden&agent_variant=dev'
		);
	});
});
