import {
	mkdtempSync,
	mkdirSync,
	readFileSync,
	rmSync,
	symlinkSync,
	utimesSync,
	writeFileSync
} from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mockEnv: Record<string, string | undefined> = {};
vi.mock('#lib/server/env.ts', () => ({ env: mockEnv }));

const { checkSiteData, operator, siteAssetFile, siteLegal } = await import('./site-data');
const { siteId } = await import('./site');
const { siteLegalDoc } = await import('./legal');
const { envLegalPagesOrigin } = await import('./site-config');
const { PLACEHOLDER_OPERATOR } = await import('#lib/legal/operator.ts');

const FIXTURE = fileURLToPath(new URL('../../../tests/fixtures/sites', import.meta.url));
const fixture = (rel: string) => JSON.parse(readFileSync(join(FIXTURE, rel), 'utf-8'));

let tmp = '';
/** A scratch SITES_DIR: the fixture's operator and example site.json, and `files` written under it. */
function scratch(files: Record<string, unknown> = {}, withOperator = true): string {
	tmp = mkdtempSync(join(tmpdir(), 'sites-'));
	const site = { ...fixture('example/site.json') };
	delete site.icons;
	delete site.og_image;
	const all = withOperator
		? { 'operator.json': fixture('operator.json'), 'example/site.json': site, ...files }
		: files;
	for (const [rel, body] of Object.entries(all)) write(rel, body);
	return tmp;
}
function write(rel: string, body: unknown) {
	mkdirSync(join(tmp, rel, '..'), { recursive: true });
	writeFileSync(join(tmp, rel), typeof body === 'string' ? body : JSON.stringify(body));
}

beforeEach(() => {
	for (const k of Object.keys(mockEnv)) delete mockEnv[k];
});
afterEach(() => {
	if (tmp) rmSync(tmp, { recursive: true, force: true });
	tmp = '';
});

describe('without SITES_DIR', () => {
	it('keeps the compiled placeholders and has no legal set', () => {
		expect(operator()).toBe(PLACEHOLDER_OPERATOR);
		expect(siteLegal('en')).toBeNull();
		expect(checkSiteData()).toMatchObject({ site: 'pacod', operator: 'placeholder', legal: [] });
	});
});

describe('with the fixture', () => {
	beforeEach(() => {
		mockEnv.SITES_DIR = FIXTURE;
		mockEnv.SITE_ID = 'example';
	});

	it('reads the operator, each language falling back to English', () => {
		const op = operator();
		expect(op.name.bg).toBe('Пример и Фикстура ЕООД');
		expect(op.name.ru).toBe('Example & Fixture Ltd');
		expect(op.hours.de).toBe('Mon–Fri, 9:00–17:00');
		expect(op).toMatchObject({ eik: '000000001', countryCode: 'BG', domain: 'example.org' });
	});

	it('checks everything at start', () => {
		expect(checkSiteData()).toMatchObject({
			site: 'example',
			kind: 'reading',
			siteFile: true,
			operator: 'file',
			legal: ['de', 'en'],
			termsVersion: 'example-2026-01-01'
		});
	});

	it('serves the asked language, else English', () => {
		expect(siteLegal('de')?.locale).toBe('de');
		expect(siteLegal('bg')?.locale).toBe('en');
	});

	it('fills tokens: raw in text, escaped in HTML', () => {
		const terms = siteLegalDoc('terms', 'en')!;
		expect(terms.lead).toBe('The agreement between you and Example & Fixture Ltd.');
		expect(terms.updatedLine).toBe('Last updated: 1 January 2026');
		expect(terms.sections[0].blocks[0]).toEqual({
			k: 'p',
			html: 'These terms are between you and Example &amp; Fixture Ltd for Example Readings (example.org).'
		});
		const privacy = siteLegalDoc('privacy', 'en')!;
		expect(privacy.sections[0].blocks[1]).toEqual({
			k: 'ul',
			items: ['Account activity is kept for 6 months.']
		});
		const contact = siteLegalDoc('contact', 'de')!;
		expect(JSON.stringify(contact)).toContain('tel:+359000000001');
		expect(siteLegalDoc('contactForm', 'en')?.hint).toContain('mailto:legal@example.org');
		expect(siteLegalDoc('about', 'en')).toBeNull();
	});
});

describe('fails closed', () => {
	it('refuses a SITES_DIR that is not mounted', () => {
		mockEnv.SITES_DIR = '/nonexistent/sites';
		expect(() => checkSiteData()).toThrow(/not a directory/);
	});

	it('refuses a SITES_DIR without operator.json', () => {
		mockEnv.SITES_DIR = scratch({}, false);
		expect(() => checkSiteData()).toThrow(/operator\.json: missing/);
	});

	it('refuses markup in the operator', () => {
		mockEnv.SITES_DIR = scratch({
			'operator.json': { ...fixture('operator.json'), name: { en: 'Evil <b>Ltd</b>' } }
		});
		expect(() => checkSiteData()).toThrow(/operator\.json: name\.en: may not contain/);
	});

	it('refuses an unknown token', () => {
		const set = fixture('example/legal/en.json');
		set.docs.terms.lead = 'Fax us at {operator.fax}.';
		mockEnv.SITES_DIR = scratch({ 'example/legal/en.json': set });
		mockEnv.SITE_ID = 'example';
		expect(() => checkSiteData()).toThrow(/docs\.terms\.lead: unknown token \{operator\.fax\}/);
	});

	it('refuses a file for a language the app does not have', () => {
		mockEnv.SITES_DIR = scratch({ 'example/legal/fr.json': fixture('example/legal/en.json') });
		mockEnv.SITE_ID = 'example';
		expect(() => checkSiteData()).toThrow(/fr\.json: not one of the app's languages/);
	});

	it('refuses languages that disagree on the Terms version', () => {
		const de = fixture('example/legal/de.json');
		de.terms_version = 'example-2026-02-02';
		mockEnv.SITES_DIR = scratch({
			'example/legal/en.json': fixture('example/legal/en.json'),
			'example/legal/de.json': de
		});
		mockEnv.SITE_ID = 'example';
		expect(() => checkSiteData()).toThrow(/terms_version/);
	});

	it('refuses a bad SITE_ID and a bad LEGAL_PAGES_ORIGIN', () => {
		mockEnv.SITE_ID = 'Not A Site';
		expect(() => siteId()).toThrow(/SITE_ID/);
		delete mockEnv.SITE_ID;
		mockEnv.LEGAL_PAGES_ORIGIN = 'https://www.example.com/legal';
		expect(() => envLegalPagesOrigin()).toThrow(/LEGAL_PAGES_ORIGIN/);
	});

	it('refuses a site other than the default without its site.json', () => {
		mockEnv.SITE_ID = 'other';
		expect(() => checkSiteData()).toThrow(/SITE_ID other needs SITES_DIR/);
		mockEnv.SITES_DIR = scratch();
		expect(() => checkSiteData()).toThrow(/other\/site\.json: missing/);
	});

	it('refuses an invalid site.json', () => {
		const site = fixture('example/site.json');
		site.paths.redirects.push({ from: '/a', to: '/b/*' });
		mockEnv.SITES_DIR = scratch({ 'example/site.json': site });
		mockEnv.SITE_ID = 'example';
		expect(() => checkSiteData()).toThrow(/site\.json: paths\.redirects\.4\.to: to may end in/);
	});

	it('refuses a site.json naming a /site-assets/ file that is not there', () => {
		const site = fixture('example/site.json');
		mockEnv.SITES_DIR = scratch({ 'example/site.json': site });
		mockEnv.SITE_ID = 'example';
		expect(() => checkSiteData()).toThrow(/og_image: \/site-assets\/og\.png is not a file/);
	});
});

describe('after start', () => {
	it('keeps the last good file when one turns invalid', () => {
		mockEnv.SITES_DIR = scratch({ 'example/legal/en.json': fixture('example/legal/en.json') });
		mockEnv.SITE_ID = 'example';
		expect(siteLegal('en')?.set.terms_version).toBe('example-2026-01-01');

		write('example/legal/en.json', '{ not json');
		const later = new Date(Date.now() + 5000);
		utimesSync(join(tmp, 'example/legal/en.json'), later, later);
		expect(siteLegal('en')?.set.terms_version).toBe('example-2026-01-01');
	});

	it('picks up a changed file', () => {
		const set = fixture('example/legal/en.json');
		mockEnv.SITES_DIR = scratch({ 'example/legal/en.json': set });
		mockEnv.SITE_ID = 'example';
		expect(siteLegalDoc('terms', 'en')?.title).toBe('Terms of Use');

		set.docs.terms.title = 'Terms of Service';
		write('example/legal/en.json', set);
		const later = new Date(Date.now() + 5000);
		utimesSync(join(tmp, 'example/legal/en.json'), later, later);
		expect(siteLegalDoc('terms', 'en')?.title).toBe('Terms of Service');
	});
});

describe('/site-assets/', () => {
	beforeEach(() => {
		mockEnv.SITES_DIR = FIXTURE;
		mockEnv.SITE_ID = 'example';
	});

	it("serves the site's static files", () => {
		expect(siteAssetFile('icon.svg')).toMatch(/example\/static\/icon\.svg$/);
		expect(siteAssetFile('missing.svg')).toBeNull();
	});

	it('never leaves the folder', () => {
		for (const rel of ['../site.json', '../../operator.json', '.hidden', 'a/../icon.svg', '']) {
			expect(siteAssetFile(rel)).toBeNull();
		}
		mockEnv.SITES_DIR = scratch({ 'example/static/ok.txt': 'ok' });
		symlinkSync(join(tmp, 'operator.json'), join(tmp, 'example/static/out.json'));
		expect(siteAssetFile('ok.txt')).not.toBeNull();
		expect(siteAssetFile('out.json')).toBeNull();
	});
});
