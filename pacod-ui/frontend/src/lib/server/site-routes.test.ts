/**
 * The crawler files, the manifest, the "get the app" page and the reading door, per
 * site: unchanged for the default site, the site's own for the fixture's reading site.
 */
import { fileURLToPath } from 'node:url';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mockEnv: Record<string, string | undefined> = {};
vi.mock('#lib/server/env.ts', () => ({ env: mockEnv }));

const robots = await import('../../routes/robots.txt/+server');
const sitemap = await import('../../routes/sitemap.xml/+server');
const llms = await import('../../routes/llms.txt/+server');
const manifest = await import('../../routes/manifest.webmanifest/+server');
const assets = await import('../../routes/site-assets/[...file]/+server');
const appPage = await import('../../routes/(marketing)/app/+page.server');
const marketing = await import('../../routes/(marketing)/+layout.server');
const readingLayout = await import('../../routes/(reading)/+layout.server');
const { resetAppOffer } = await import('#lib/server/app-offer.ts');
const { DISALLOWED_PREFIXES } = await import('#lib/seo/routes.ts');

const FIXTURE = fileURLToPath(new URL('../../../tests/fixtures/sites', import.meta.url));

type Handler = (event: unknown) => Response | Promise<Response>;
const offline = (() => Promise.reject(new Error('offline'))) as unknown as typeof fetch;
async function get(handler: unknown, href: string, params: Record<string, string> = {}) {
	const res = await (handler as Handler)({
		url: new URL(href),
		params,
		setHeaders: () => {},
		fetch: offline
	});
	return { res, text: await res.text() };
}

beforeEach(() => {
	for (const k of Object.keys(mockEnv)) delete mockEnv[k];
	mockEnv.SITE_URL = 'https://site.example';
});

describe('the default site, as before', () => {
	it('robots.txt keeps the platform prefixes away', async () => {
		const { text } = await get(robots.GET, 'https://site.example/robots.txt');
		const disallowed = text
			.split('\n')
			.filter((l) => l.startsWith('Disallow: '))
			.map((l) => l.slice('Disallow: '.length));
		expect(disallowed).toEqual(DISALLOWED_PREFIXES);
		expect(text).toContain('Sitemap: https://site.example/sitemap.xml');
	});

	it('the manifest is the platform’s', async () => {
		const { text } = await get(manifest.GET, 'https://site.example/manifest.webmanifest');
		expect(JSON.parse(text)).toMatchObject({
			name: 'PACOD',
			start_url: '/',
			theme_color: '#0e6e57',
			background_color: '#ffffff',
			icons: [{ src: '/icon-192.png' }, { src: '/icon-512.png' }, { src: '/icon-512.png' }]
		});
	});

	it('the sitemap lists the landing page, the agents and the legal pages', async () => {
		const { text } = await get(sitemap.GET, 'https://site.example/sitemap.xml');
		const locs = [...text.matchAll(/<loc>([^<]+)<\/loc>/g)].map((m) => m[1]);
		expect(locs).toEqual([
			'https://site.example/',
			'https://site.example/agents/starter',
			'https://site.example/agents/tax',
			'https://site.example/about',
			'https://site.example/contact',
			'https://site.example/privacy',
			'https://site.example/terms',
			'https://site.example/cookies'
		]);
	});

	it('llms.txt describes the platform', async () => {
		const { text } = await get(llms.GET, 'https://site.example/llms.txt');
		expect(text).toMatch(/^# PACOD\n/);
		expect(text).toContain('## Agents');
		expect(text).toContain('https://site.example/about?lang=en');
	});
});

describe('a reading site', () => {
	beforeEach(() => {
		mockEnv.SITES_DIR = FIXTURE;
		mockEnv.SITE_ID = 'example';
		mockEnv.SITE_NAME = 'PACOD';
	});

	it('robots.txt keeps its private pages away, plus its own', async () => {
		const { text } = await get(robots.GET, 'https://site.example/robots.txt');
		expect(text).toContain('Disallow: /read/\n');
		expect(text).toContain('Disallow: /r/\n');
		expect(text).toContain('Disallow: /old/\n');
		expect(text).not.toContain('Disallow: /chat');
	});

	it('the manifest is the site’s: name, icons, colours, start page', async () => {
		const { text } = await get(manifest.GET, 'https://site.example/manifest.webmanifest');
		expect(JSON.parse(text)).toMatchObject({
			name: 'Example Readings',
			start_url: '/read',
			theme_color: '#1d1b1a',
			background_color: '#f4efe6'
		});
		expect(JSON.parse(text).icons[0].src).toBe('/site-assets/icon-192.png');
	});

	it('the sitemap lists its door and the legal pages it has (no about)', async () => {
		const { text } = await get(sitemap.GET, 'https://site.example/sitemap.xml');
		const locs = [...text.matchAll(/<loc>([^<]+)<\/loc>/g)].map((m) => m[1]);
		expect(locs).toEqual([
			'https://site.example/read',
			'https://site.example/contact',
			'https://site.example/privacy',
			'https://site.example/terms',
			'https://site.example/cookies'
		]);
	});

	it('llms.txt describes the reading app and links only what exists', async () => {
		const { text } = await get(llms.GET, 'https://site.example/llms.txt');
		expect(text).toMatch(/^# Example Readings\n/);
		expect(text).toContain('https://site.example/read?lang=en');
		expect(text).toContain('https://site.example/terms?lang=en');
		expect(text).not.toContain('/about');
		expect(text).not.toContain('## Agents');
	});

	it('serves its static files, SVG without scripts', async () => {
		const { res, text } = await get(assets.GET, 'https://site.example/site-assets/icon.svg', {
			file: 'icon.svg'
		});
		expect(res.headers.get('content-type')).toBe('image/svg+xml');
		expect(res.headers.get('content-security-policy')).toContain("default-src 'none'");
		expect(text).toContain('<svg');
		await expect(
			get(assets.GET, 'https://site.example/site-assets/x', { file: '../site.json' })
		).rejects.toMatchObject({ status: 404 });
		await expect(
			get(assets.GET, 'https://site.example/site-assets/x', { file: 'icon.exe' })
		).rejects.toMatchObject({ status: 404 });
	});
});

describe('the "get the app" page (/app)', () => {
	const INFO = {
		apk_enabled: true,
		play_store_url: '',
		app_store_url: '',
		current: {
			id: 3,
			version_name: '1.2',
			version_code: 12,
			min_sdk: 35,
			bytes: 1000,
			sha256: 'a'.repeat(64),
			notes: { en: 'Hi' },
			released_at: null
		}
	};
	type Load = (event: unknown) => Promise<Record<string, unknown>>;
	async function load(info: unknown, user: unknown = null) {
		const headers: Record<string, string> = {};
		const calls: string[] = [];
		const data = await (appPage.load as unknown as Load)({
			url: new URL('https://site.example/app'),
			setHeaders: (h: Record<string, string>) => Object.assign(headers, h),
			locals: {
				rid: 'r1',
				user,
				apiFetch: async (path: string) => {
					calls.push(path);
					return info === null
						? new Response('{}', { status: 503 })
						: new Response(JSON.stringify(info), { status: 200 });
				}
			}
		});
		return { data, headers, calls };
	}

	it('offers the current build, with a QR code of the page in the theme colours', async () => {
		const { data, headers, calls } = await load(INFO);
		expect(calls).toEqual(['/api/v1/public/app-releases/current']);
		expect(data).toMatchObject({ signedIn: false, pageUrl: 'https://site.example/app' });
		expect((data.info as typeof INFO).current.id).toBe(3);
		expect(data.qrSvg).toContain('#0e6e57');
		expect(data.texts).toEqual({ description: null, eyebrow: null, heading: null, lead: null });
		// Live data: never the public pages' shared cache.
		expect(headers['cache-control']).toBe('private, no-cache');
	});

	it("words the page the site's way on a site that says so", async () => {
		mockEnv.SITES_DIR = FIXTURE;
		mockEnv.SITE_ID = 'example';
		const { data } = await load(INFO, { sub: 'u1' });
		expect(data.signedIn).toBe(true);
		expect(data.qrSvg).toContain('#1d1b1a');
		expect(data.qrSvg).toContain('#f4efe6');
		expect((data.texts as Record<string, string | null>).heading).toBe('Readings in your pocket');
	});

	it('shows "not available" when the backend does not answer', async () => {
		const { data } = await load(null);
		expect(data.info).toBeNull();
	});

	it('is the one public page left out of the shared cache', async () => {
		type LayoutLoad = (event: unknown) => Promise<unknown>;
		const headersFor = async (id: string) => {
			const headers: Record<string, string> = {};
			await (marketing.load as unknown as LayoutLoad)({
				route: { id },
				setHeaders: (h: Record<string, string>) => Object.assign(headers, h)
			});
			return headers['cache-control'];
		};
		expect(await headersFor('/(marketing)/terms')).toContain('s-maxage=600');
		expect(await headersFor('/(marketing)/app')).toBeUndefined();
	});

	it('is in no built-in sitemap: it is not indexed before a store link exists', async () => {
		const { text } = await get(sitemap.GET, 'https://site.example/sitemap.xml');
		expect(text).not.toContain('/app<');
		mockEnv.SITES_DIR = FIXTURE;
		mockEnv.SITE_ID = 'example';
		const reading = await get(sitemap.GET, 'https://site.example/sitemap.xml');
		expect(reading.text).not.toContain('/app');
	});
});

describe('the reading door wears the site agent’s look before sign-in', () => {
	const SPEC = { profile_id: 'leaf-reader', spec: { texts: { brand: { en: 'Leaves' } } } };
	type Load = (event: unknown) => Promise<Record<string, unknown>>;
	async function load(user: unknown, answers: Record<string, unknown> = {}) {
		resetAppOffer();
		const calls: string[] = [];
		const data = await (readingLayout.load as unknown as Load)({
			url: new URL('https://site.example/read'),
			locals: {
				rid: 'r1',
				user,
				apiFetch: async (path: string) => {
					calls.push(path);
					const key = Object.keys(answers).find((k) => path.startsWith(k));
					return key === undefined
						? new Response('{}', { status: 404 })
						: new Response(JSON.stringify(answers[key]), { status: 200 });
				}
			}
		});
		return { data, calls };
	}

	beforeEach(() => {
		mockEnv.SITES_DIR = FIXTURE;
		mockEnv.SITE_ID = 'example';
	});

	it('a signed-out visitor gets the site’s reading agent’s public spec', async () => {
		const { data, calls } = await load(null, { '/api/v1/public/reading-spec/': SPEC });
		expect(calls).toContain('/api/v1/public/reading-spec/leaf-reader');
		expect(data).toMatchObject({ signedIn: false, agent: null, info: SPEC });
	});

	it('the door stays neutral when the API has no such agent, or on a site that names none', async () => {
		expect((await load(null)).data.info).toBeNull();
		delete mockEnv.SITES_DIR;
		delete mockEnv.SITE_ID;
		const { data, calls } = await load(null, { '/api/v1/public/reading-spec/': SPEC });
		expect(data.info).toBeNull();
		expect(calls.some((c) => c.includes('reading-spec'))).toBe(false);
	});

	it('a signed-in visitor without a reading agent sees it too', async () => {
		const { data } = await load(
			{ sub: 'u1' },
			{ '/api/v1/my-profiles': [], '/api/v1/public/reading-spec/': SPEC }
		);
		expect(data).toMatchObject({ signedIn: true, agent: null, info: SPEC });
	});

	it('an agent of one’s own is read with the session, not publicly', async () => {
		const own = { ...SPEC, profile_id: 'mine' };
		const { data, calls } = await load(
			{ sub: 'u1' },
			{
				'/api/v1/my-profiles': [
					{ id: 'mine', name: 'Mine', ui_kind: 'reading', release_state: 'prod' }
				],
				'/api/v1/reading-spec?': own
			}
		);
		expect(data.info).toEqual(own);
		expect(calls).toContain('/api/v1/reading-spec?profile_id=mine&agent_variant=prod');
		expect(calls.some((c) => c.startsWith('/api/v1/public/reading-spec'))).toBe(false);
	});
});
