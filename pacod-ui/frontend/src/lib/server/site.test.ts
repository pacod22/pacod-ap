import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mockEnv: Record<string, string | undefined> = {};
vi.mock('#lib/server/env.ts', () => ({ env: mockEnv }));

const { currentSite, defaultSite, isAllowedPath, parseSite, redirectFor, site } =
	await import('./site');
const { sessionPrefix } = await import('./session');

const FIXTURE = fileURLToPath(new URL('../../../tests/fixtures/sites', import.meta.url));

let tmp = '';
beforeEach(() => {
	for (const k of Object.keys(mockEnv)) delete mockEnv[k];
});
afterEach(() => {
	if (tmp) rmSync(tmp, { recursive: true, force: true });
	tmp = '';
});

const parse = (raw: Record<string, unknown>) =>
	parseSite({ format: 'pacod-site/1', ...raw }, 'site.json');

describe('the default site', () => {
	it('is the platform as before: every page, `/` the landing page, sign-in to /chat', () => {
		const s = site();
		expect(s).toMatchObject({
			id: 'pacod',
			kind: 'app',
			home: null,
			landing: '/chat',
			allowed: null,
			redirects: [],
			icons: null,
			name: null,
			theme: { color: '#0e6e57', background: '#ffffff' },
			fromFile: false
		});
		expect(currentSite()).toBe('pacod');
		for (const path of ['/', '/chat', '/dashboard', '/agents/tax', '/read']) {
			expect(isAllowedPath(s, path)).toBe(true);
		}
	});

	it('reads its site.json when there is one, and goes without when not', () => {
		mockEnv.SITES_DIR = FIXTURE;
		expect(site()).toEqual(defaultSite());
	});

	it('a site other than the default needs its site.json', () => {
		mockEnv.SITE_ID = 'other';
		expect(() => site()).toThrow(/SITE_ID other needs SITES_DIR/);
	});
});

describe('a reading site (the fixture)', () => {
	beforeEach(() => {
		mockEnv.SITES_DIR = FIXTURE;
		mockEnv.SITE_ID = 'example';
	});

	it('takes the defaults of its kind', () => {
		const s = site();
		expect(s).toMatchObject({
			id: 'example',
			kind: 'reading',
			home: '/read',
			landing: '/read',
			readingAgent: 'leaf-reader',
			theme: { color: '#1d1b1a', background: '#f4efe6' },
			icons: { favicon: '/site-assets/icon.svg', icon192: '/site-assets/icon-192.png' },
			fromFile: true
		});
		expect(currentSite()).toBe('example');
	});

	it('serves the reading app, its legal pages and the infrastructure, nothing else', () => {
		const s = site();
		const served = [
			'/',
			'/read',
			'/read/leaf',
			'/readings',
			'/readings/abc',
			'/library/stones/flat-1',
			'/me',
			'/r/xyz',
			'/app',
			'/terms',
			'/about',
			'/auth/callback',
			'/api/v1/readings',
			'/_app/immutable/x.js',
			'/internal/metrics',
			'/health',
			'/t/pv',
			'/site-assets/icon.svg',
			'/robots.txt',
			'/manifest.webmanifest',
			'/login'
		];
		const refused = [
			'/chat',
			'/dashboard',
			'/agents/tax',
			'/metrics',
			'/meet',
			'/reader',
			'/library',
			'/r',
			'/registered',
			'/terms-and-more',
			'/healthz',
			'/app-releases',
			'/apps'
		];
		for (const path of served) expect(isAllowedPath(s, path), path).toBe(true);
		for (const path of refused) expect(isAllowedPath(s, path), path).toBe(false);
	});

	it('adds paths.allowed to its own', () => {
		const s = parse({ kind: 'reading', paths: { allowed: ['/offer', '/promo/'] } });
		expect(isAllowedPath(s, '/offer')).toBe(true);
		expect(isAllowedPath(s, '/promo/x')).toBe(true);
		expect(isAllowedPath(s, '/promo')).toBe(false);
		expect(isAllowedPath(s, '/read')).toBe(true);
		const app = parse({ paths: { allowed: ['/chat'] } });
		expect(isAllowedPath(app, '/chat/x')).toBe(true);
		expect(isAllowedPath(app, '/dashboard')).toBe(false);
	});
});

describe('redirects', () => {
	const r = parse({
		paths: {
			redirects: [
				{ from: '/old', to: '/read' },
				{ from: '/old/read/*', to: '/read/*' },
				{ from: '/old/enter/*', to: '/login', status: 307 },
				{ from: '/legal/*', to: 'https://www.example.com/*', status: 308 },
				{ from: '/x/*', to: '/*' }
			]
		}
	}).redirects;

	it('match a path exactly (a trailing slash too), the query kept', () => {
		expect(redirectFor(r, '/old', '?lang=bg')).toEqual({
			status: 301,
			location: '/read?lang=bg'
		});
		expect(redirectFor(r, '/old/', '')?.location).toBe('/read');
		expect(redirectFor(r, '/older', '')).toBeNull();
	});

	it('carry the rest of the path under a /*, to this site or another', () => {
		expect(redirectFor(r, '/old/read/leaf', '')?.location).toBe('/read/leaf');
		expect(redirectFor(r, '/old/enter/forgot', '?a=1')).toEqual({
			status: 307,
			location: '/login?a=1'
		});
		expect(redirectFor(r, '/legal/terms', '?lang=de')).toEqual({
			status: 308,
			location: 'https://www.example.com/terms?lang=de'
		});
	});

	it('never turn into a protocol-relative URL', () => {
		expect(redirectFor(r, '/x//evil.example', '')?.location).toBe('/evil.example');
		expect(redirectFor(r, '/x/', '')?.location).toBe('/');
	});

	it('refuse what is not a redirect', () => {
		const bad = [
			{ from: '/a', to: '/b/*' },
			{ from: '/a', to: '/b', status: 200 },
			{ from: 'a', to: '/b' },
			{ from: '//a', to: '/b' },
			{ from: '/a', to: 'javascript:alert(1)' },
			{ from: '/a', to: '//evil.example/x' }
		];
		for (const redirect of bad) {
			expect(() => parse({ paths: { redirects: [redirect] } }), JSON.stringify(redirect)).toThrow(
				/site\.json: paths\.redirects/
			);
		}
	});
});

describe('site.json', () => {
	it('refuses unknown keys, bad colours, origins and names', () => {
		expect(() => parse({ colour: 'red' })).toThrow(/Unrecognized key/);
		expect(() => parse({ theme: { color: 'red', background: '#fff' } })).toThrow(/theme\.color/);
		expect(() => parse({ legal: { origin: 'https://www.example.com/legal' } })).toThrow(
			/legal\.origin/
		);
		expect(() => parse({ name: { en: 'Evil <b>' } })).toThrow(/name\.en/);
		expect(() => parse({ icons: { favicon: 'javascript:x' } })).toThrow(/icons/);
	});

	it('takes texts for the keys a page offers, in plain text', () => {
		expect(
			parse({ texts: { 'app.heading': { en: 'Take us along', bg: 'Вземи ни' } } }).texts
		).toEqual({ 'app.heading': { en: 'Take us along', bg: 'Вземи ни' } });
		expect(parse({}).texts).toEqual({});
		expect(() => parse({ texts: { 'app.title': { en: 'x' } } })).toThrow(/texts/);
		expect(() => parse({ texts: { 'app.lead': {} } })).toThrow(/at least one language/);
		expect(() => parse({ texts: { 'app.lead': { english: 'x' } } })).toThrow(/language code/);
		expect(() => parse({ texts: { 'app.lead': { en: ' ' } } })).toThrow(/texts/);
	});

	it('takes legal.origin as an origin', () => {
		expect(parse({ legal: { origin: 'https://www.example.com/' } }).legalOrigin).toBe(
			'https://www.example.com'
		);
	});

	it('reads a changed file (cached until it changes)', () => {
		tmp = mkdtempSync(join(tmpdir(), 'site-'));
		mkdirSync(join(tmp, 'example'));
		const file = join(tmp, 'example', 'site.json');
		writeFileSync(file, JSON.stringify({ format: 'pacod-site/1', kind: 'reading' }));
		mockEnv.SITES_DIR = tmp;
		mockEnv.SITE_ID = 'example';
		expect(site().home).toBe('/read');
		writeFileSync(
			file,
			JSON.stringify({ format: 'pacod-site/1', kind: 'reading', home: '/read/leaf' })
		);
		expect(site().home).toBe('/read/leaf');
	});
});

describe('sessions', () => {
	it('keep the default prefix on the default site and their own on another', () => {
		expect(sessionPrefix('pacod')).toBe('app_session');
		expect(sessionPrefix('example')).toBe('app_session-example');
	});
});
