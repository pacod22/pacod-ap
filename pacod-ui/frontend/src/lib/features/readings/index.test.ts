import { afterEach, describe, expect, it, vi } from 'vitest';
import {
	fetchPhotos,
	fill,
	kindOf,
	localized,
	lookStyle,
	rereadHref,
	svgDataUrl,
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
