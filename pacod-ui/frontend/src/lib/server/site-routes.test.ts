/**
 * The crawler files and the manifest, per site: unchanged for the default site,
 * the site's own for the fixture's reading site.
 */
import { fileURLToPath } from 'node:url';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mockEnv: Record<string, string | undefined> = {};
vi.mock('$env/dynamic/private', () => ({ env: mockEnv }));

const robots = await import('../../routes/robots.txt/+server');
const sitemap = await import('../../routes/sitemap.xml/+server');
const llms = await import('../../routes/llms.txt/+server');
const manifest = await import('../../routes/manifest.webmanifest/+server');
const assets = await import('../../routes/site-assets/[...file]/+server');
const { DISALLOWED_PREFIXES } = await import('$lib/seo/routes');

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
