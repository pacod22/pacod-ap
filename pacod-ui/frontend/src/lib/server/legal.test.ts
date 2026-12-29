import { fileURLToPath } from 'node:url';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { isHttpError, isRedirect } from '@sveltejs/kit';

const mockEnv: Record<string, string | undefined> = {};
vi.mock('#lib/server/env.ts', () => ({ env: mockEnv }));

let locale = 'en';
vi.mock('#lib/paraglide/runtime.js', async (importOriginal) => ({
	...(await importOriginal<typeof import('#lib/paraglide/runtime.js')>()),
	getLocale: () => locale
}));

const { legalHref, servedLegalPaths, termsVersion, unservedLegalPaths } = await import('./legal');
const terms = await import('../../routes/(marketing)/terms/+page.server');
const contact = await import('../../routes/(marketing)/contact/+page.server');
const about = await import('../../routes/(marketing)/about/+page.server');
const { TERMS_VERSION } = await import('#lib/legal/company.ts');
const { sitemapRoutes } = await import('#lib/seo/routes.ts');

const FIXTURE = fileURLToPath(new URL('../../../tests/fixtures/sites', import.meta.url));

type Load = (event: { url: URL }) => unknown;
const run = (load: unknown, href: string) => (load as Load)({ url: new URL(href) });

beforeEach(() => {
	for (const k of Object.keys(mockEnv)) delete mockEnv[k];
	locale = 'en';
});

describe('/terms', () => {
	it("renders the site's own legal set", () => {
		mockEnv.SITES_DIR = FIXTURE;
		mockEnv.SITE_ID = 'example';
		locale = 'de';
		const { doc } = run(terms.load, 'https://example.org/terms?lang=de') as {
			doc: { title: string; lead: string };
		};
		expect(doc.title).toBe('Nutzungsbedingungen');
		expect(doc.lead).toBe('Die Vereinbarung zwischen dir und Example & Fixture Ltd.');
		expect(termsVersion()).toBe('example-2026-01-01');
	});

	it("else sends the visitor to the operator's website, path and query kept", () => {
		mockEnv.SITES_DIR = FIXTURE;
		mockEnv.LEGAL_PAGES_ORIGIN = 'https://www.example.com';
		let thrown: unknown;
		try {
			run(terms.load, 'https://app.example.com/terms?lang=bg');
		} catch (err) {
			thrown = err;
		}
		expect(isRedirect(thrown)).toBe(true);
		expect(thrown).toMatchObject({
			status: 302,
			location: 'https://www.example.com/terms?lang=bg'
		});
	});

	it("else renders the compiled document with the operator's facts", () => {
		mockEnv.SITES_DIR = FIXTURE;
		const { doc } = run(terms.load, 'https://app.example.com/terms') as { doc: { lead: string } };
		expect(doc.lead).toContain('Example & Fixture Ltd');
		expect(termsVersion()).toBe(TERMS_VERSION);
	});

	it('and without SITES_DIR, the compiled placeholders as before', () => {
		const { doc } = run(terms.load, 'https://app.example.com/terms') as { doc: { lead: string } };
		expect(doc.lead).toContain('Example Operator Ltd');
	});
});

describe('/contact', () => {
	it('takes the form labels from the same source as the document', () => {
		mockEnv.SITES_DIR = FIXTURE;
		mockEnv.SITE_ID = 'example';
		const { doc, form } = run(contact.load, 'https://example.org/contact') as {
			doc: { title: string };
			form: { heading: string };
		};
		expect(doc.title).toBe('Contact');
		expect(form.heading).toBe('Write to us');
	});
});

describe('sitemap and llms.txt', () => {
	it('leave out the pages that redirect and link them where they live', () => {
		mockEnv.LEGAL_PAGES_ORIGIN = 'https://www.example.com';
		const skip = unservedLegalPaths();
		expect([...skip].sort()).toEqual(['/about', '/contact', '/cookies', '/privacy', '/terms']);
		expect(sitemapRoutes(['starter'], skip).map((r) => r.path)).toEqual(['/', '/agents/starter']);
		expect(legalHref('https://app.example.com', 'privacy', 'en')).toBe(
			'https://www.example.com/privacy?lang=en'
		);
	});

	it("keep a site's own pages here (about falls through: the set has none)", () => {
		mockEnv.SITES_DIR = FIXTURE;
		mockEnv.SITE_ID = 'example';
		mockEnv.LEGAL_PAGES_ORIGIN = 'https://www.example.com';
		expect([...unservedLegalPaths()]).toEqual(['/about']);
		expect(legalHref('https://example.org', 'terms', 'en')).toBe(
			'https://example.org/terms?lang=en'
		);
		expect(legalHref('https://example.org', 'about', 'en')).toBe(
			'https://www.example.com/about?lang=en'
		);
	});

	it('on a reading site, a page without a document is nowhere (never the compiled one)', () => {
		mockEnv.SITES_DIR = FIXTURE;
		mockEnv.SITE_ID = 'example';
		expect([...servedLegalPaths()].sort()).toEqual(['/contact', '/cookies', '/privacy', '/terms']);
		expect(legalHref('https://example.org', 'about', 'en')).toBeNull();
		let thrown: unknown;
		try {
			run(about.load, 'https://example.org/about');
		} catch (err) {
			thrown = err;
		}
		expect(isHttpError(thrown, 404)).toBe(true);
	});
});
