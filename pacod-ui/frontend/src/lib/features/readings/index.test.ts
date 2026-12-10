import { describe, expect, it } from 'vitest';
import { fill, kindOf, localized, lookStyle, svgDataUrl, type ReadingSpec } from './index';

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
