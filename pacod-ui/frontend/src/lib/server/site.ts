/**
 * This frontend's site: `SITE_ID`, and what `<SITES_DIR>/<SITE_ID>/site.json`
 * (`pacod-site/1`) says about it.
 *
 * One image serves several public sites, one container each: the container's
 * `SITE_ID` picks its folder in the deployment's data directory (`SITES_DIR`).
 * The default site, `pacod`, needs no file — without one it is the platform's web
 * app exactly as before. Any other `SITE_ID` must have its `site.json`
 * (`checkSiteData()` stops the server otherwise): a typo in a folder name must not
 * serve the whole app under another site's name.
 *
 * `SITE_ID` is also the analytics `site` value: the backend receives it in the
 * `X-Pacod-Site` header on every call this server makes (it must be one of the
 * API's `ANALYTICS_TRUSTED_SITES`), and every metric carries it as the `site`
 * label. The other backend sites (`internal` for workers, `unknown`) never
 * originate here.
 *
 * What a site.json can say (defaults for kind `app` | `reading`):
 *
 *   kind             `app` (the platform: landing page, chat, admin) or `reading` (a
 *                    reading agent's site: the reading app and its legal pages only)
 *   name{lang}       the brand (`og:site_name`, titles, manifest, `{site.name}`);
 *                    default `SITE_NAME`, else PACOD
 *   home             where `/` goes; app: nowhere (`/` is the landing page), reading: /read
 *   landing          where sign-in lands without a destination; app: /chat, reading: home
 *   reading_agent    the reading app's agent when a link names none (a profile id)
 *   icons, og_image  paths (`/site-assets/…` serves the site's `static/` folder) or https URLs
 *   theme            `color` (theme-color, manifest) and `background` (manifest)
 *   legal.origin     where the legal pages live when the site has no legal set of its
 *                    own (default `LEGAL_PAGES_ORIGIN`)
 *   paths.allowed    pages served besides the sign-in, the API and the site files;
 *                    app: every page, reading: the reading app and the legal pages (+ these)
 *   paths.redirects  `{from, to, status}` for old addresses; `from` may end in `/*`, and
 *                    then `to` too (the rest of the path carried over); `to` may be on
 *                    another origin
 *   seo              `sitemap` (replaces the built-in list), `robots_disallow` (added),
 *                    `llms_md` (the whole llms.txt; `{origin}` and `{site.name}` filled in)
 *   texts{key{lang}} the site's own wording where a page offers it (`SITE_TEXT_KEYS`),
 *                    plain text; a page falls back to its compiled, neutral text
 *
 * The site's origin is `SITE_URL` and its languages `ENABLED_LOCALES`: both are per
 * container already, and the sign-in needs `SITE_URL` anyway.
 *
 * A leaf module (zod, the env and `data-file.ts` only): `site-config.ts` and
 * `site-data.ts` build on it, and `metrics.ts` reads `currentSite()` while the
 * server's modules are still loading.
 */
import { join } from 'node:path';
import { env } from '$env/dynamic/private';
import { z } from 'zod';
import { read, SiteDataError } from './data-file';

export const SITE_HEADER = 'X-Pacod-Site';
/**
 * Marks a server-side (SSR) call. The page request that triggered it is already
 * counted here, so the backend does not record a second, API-kind row for it.
 */
export const INTERNAL_HEADER = 'X-Pacod-Internal';

export const DEFAULT_SITE_ID = 'pacod';
const SITE_ID = /^[a-z0-9][a-z0-9-]{0,15}$/;
const LANG = /^[a-z]{2}(-[A-Za-z]{2,4})?$/;

/** The mounted data directory, or '' (none: compiled defaults). */
export function sitesDir(): string {
	return (env.SITES_DIR ?? '').trim();
}

/** This frontend's site (`SITE_ID`, default `pacod`): its folder in `SITES_DIR`. */
export function siteId(): string {
	const raw = (env.SITE_ID ?? '').trim();
	if (!raw) return DEFAULT_SITE_ID;
	if (!SITE_ID.test(raw)) {
		throw new SiteDataError(
			`SITE_ID "${raw}": lowercase letters, digits and '-', at most 16 characters`
		);
	}
	return raw;
}

/** The analytics `site` value of this frontend: its `SITE_ID`. */
export function currentSite(): string {
	return siteId();
}

// ---------------------------------------------------------------------------
// site.json
// ---------------------------------------------------------------------------

/** One path: `/`, or `/`-separated segments of URL path characters, no `//`. */
const PATH_RE = /^\/[A-Za-z0-9._~!$&'()+,;=:@%/-]*$/;
const isPath = (v: string) => PATH_RE.test(v) && !v.includes('//');
/** A path that may end in `/*`. */
const isWild = (v: string) => isPath(v.endsWith('/*') ? v.slice(0, -1) : v);
const ORIGIN_PREFIX = /^https?:\/\/[A-Za-z0-9.-]+(:\d{1,5})?(?=\/)/;

const PATH = z.string().max(200).refine(isPath, 'a path such as /read');
const WILD = z.string().max(200).refine(isWild, 'a path, which may end in /*');
const TARGET = z
	.string()
	.max(300)
	.refine(
		(v) => isWild(v.replace(ORIGIN_PREFIX, '')),
		'a path or an http(s) URL, which may end in /*'
	);
const ASSET = z
	.string()
	.max(500)
	.refine(
		(v) => (v.startsWith('https://') ? isPath(v.replace(ORIGIN_PREFIX, '')) : isPath(v)),
		'a path such as /site-assets/icon.png, or an https URL'
	);
const COLOR = z
	.string()
	.regex(/^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$/, 'a #hex colour');
const ORIGIN = z.string().refine((v) => {
	try {
		const u = new URL(v);
		return /^https?:$/.test(u.protocol) && u.origin === v.replace(/\/$/, '');
	} catch {
		return false;
	}
}, 'an origin such as https://www.example.com');
const NAME = z
	.string()
	.trim()
	.min(1)
	.max(100)
	.regex(/^[^<>"`]*$/, 'may not contain <, >, " or a backtick');

/** The texts a site.json may word itself (`texts`); a page shows its own otherwise. */
export const SITE_TEXT_KEYS = [
	// The "get the app" page (/app): its meta description, the line above the
	// heading, the heading and the paragraph under it.
	'app.description',
	'app.eyebrow',
	'app.heading',
	'app.lead'
] as const;
export type SiteTextKey = (typeof SITE_TEXT_KEYS)[number];
const TEXT = z.string().trim().min(1).max(500);

const RedirectSchema = z
	.object({
		from: WILD,
		to: TARGET,
		status: z.union([z.literal(301), z.literal(302), z.literal(307), z.literal(308)]).default(301)
	})
	.strict()
	.refine((r) => !r.to.endsWith('/*') || r.from.endsWith('/*'), {
		message: 'to may end in /* only when from does',
		path: ['to']
	});

const SiteFile = z
	.object({
		format: z.literal('pacod-site/1'),
		kind: z.enum(['app', 'reading']).default('app'),
		name: z
			.record(z.string().regex(LANG, 'a language code'), NAME)
			.refine((v) => Object.keys(v).length > 0, 'at least one language')
			.optional(),
		home: PATH.optional(),
		landing: PATH.optional(),
		reading_agent: z
			.string()
			.regex(/^[a-z0-9][a-z0-9_-]{0,63}$/, 'a profile id')
			.optional(),
		icons: z
			.object({ favicon: ASSET, icon_192: ASSET, icon_512: ASSET, apple_touch: ASSET })
			.strict()
			.optional(),
		og_image: ASSET.optional(),
		theme: z.object({ color: COLOR, background: COLOR }).strict().optional(),
		legal: z.object({ origin: ORIGIN.optional() }).strict().optional(),
		paths: z
			.object({
				allowed: z.array(PATH).max(100).optional(),
				redirects: z.array(RedirectSchema).max(200).optional()
			})
			.strict()
			.optional(),
		seo: z
			.object({
				sitemap: z
					.array(
						z
							.object({
								path: PATH,
								priority: z.number().min(0).max(1),
								changefreq: z.enum(['daily', 'weekly', 'monthly', 'yearly']).default('monthly')
							})
							.strict()
					)
					.max(500)
					.optional(),
				robots_disallow: z.array(PATH).max(100).optional(),
				llms_md: z.string().max(20000).optional()
			})
			.strict()
			.optional(),
		texts: z
			.record(
				z.enum(SITE_TEXT_KEYS),
				z
					.record(z.string().regex(LANG, 'a language code'), TEXT)
					.refine((v) => Object.keys(v).length > 0, 'at least one language')
			)
			.optional()
	})
	.strict();

export type SiteKind = 'app' | 'reading';

export interface SiteIcons {
	favicon: string;
	icon192: string;
	icon512: string;
	appleTouch: string;
}

export interface SiteRedirect {
	from: string;
	to: string;
	status: 301 | 302 | 307 | 308;
}

export interface SiteSitemapEntry {
	path: string;
	priority: number;
	changefreq: 'daily' | 'weekly' | 'monthly' | 'yearly';
}

/** A site, resolved: its site.json over the defaults of its kind. */
export interface Site {
	id: string;
	kind: SiteKind;
	/** The brand per language, or null: `SITE_NAME` (site-config.ts `siteName`). */
	name: Record<string, string> | null;
	/** Where `/` goes, or null: `/` is the landing page. */
	home: string | null;
	/** Where sign-in lands without a destination. */
	landing: string;
	readingAgent: string | null;
	/** Null: the platform's own icons (site-config.ts `brandIcons`). */
	icons: SiteIcons | null;
	/** Null: `SITE_OG_IMAGE`, else the platform's. */
	ogImage: string | null;
	theme: { color: string; background: string };
	/** Null: `LEGAL_PAGES_ORIGIN`. */
	legalOrigin: string | null;
	/** The site's own pages; null = every page (see `isAllowedPath`). */
	allowed: string[] | null;
	redirects: SiteRedirect[];
	/** Null: the built-in sitemap of the site's kind. */
	sitemap: SiteSitemapEntry[] | null;
	robotsDisallow: string[];
	llmsMd: string | null;
	/** The site's own wording, per key and language (site-config.ts `siteText`). */
	texts: Partial<Record<SiteTextKey, Record<string, string>>>;
	/** Whether a site.json describes it (false: the built-in default site). */
	fromFile: boolean;
}

/** The platform's theme: `--teal` (app.css) and the manifest's white. */
export const DEFAULT_THEME = { color: '#0e6e57', background: '#ffffff' } as const;

/** A reading site's pages: the reading app (routes/(reading)) and the legal pages. */
export const READING_SITE_PATHS: readonly string[] = [
	'/read',
	'/readings',
	'/me',
	'/r/',
	// The "get the app" page: the mobile app is the reading app's companion.
	'/app',
	'/about',
	'/contact',
	'/privacy',
	'/terms',
	'/cookies'
];

function resolveSite(s: z.infer<typeof SiteFile>, id: string, fromFile: boolean): Site {
	const reading = s.kind === 'reading';
	const home = s.home ?? (reading ? '/read' : null);
	const builtIn = reading ? READING_SITE_PATHS : null;
	const allowed =
		builtIn || s.paths?.allowed ? [...(builtIn ?? []), ...(s.paths?.allowed ?? [])] : null;
	return {
		id,
		kind: s.kind,
		name: s.name ?? null,
		home,
		landing: s.landing ?? (reading ? (home ?? '/read') : '/chat'),
		readingAgent: s.reading_agent ?? null,
		icons: s.icons
			? {
					favicon: s.icons.favicon,
					icon192: s.icons.icon_192,
					icon512: s.icons.icon_512,
					appleTouch: s.icons.apple_touch
				}
			: null,
		ogImage: s.og_image ?? null,
		theme: s.theme ?? { ...DEFAULT_THEME },
		legalOrigin: s.legal?.origin ? new URL(s.legal.origin).origin : null,
		allowed,
		redirects: s.paths?.redirects ?? [],
		sitemap: s.seo?.sitemap ?? null,
		robotsDisallow: s.seo?.robots_disallow ?? [],
		llmsMd: s.seo?.llms_md ?? null,
		texts: s.texts ?? {},
		fromFile
	};
}

/** Parse and resolve a site.json (throws SiteDataError naming the file). */
export function parseSite(raw: unknown, file: string): Site {
	const r = SiteFile.safeParse(raw);
	if (!r.success) {
		const problems = r.error.issues
			.slice(0, 5)
			.map((i) => `${i.path.join('.') || '(top)'}: ${i.message}`)
			.join('; ');
		throw new SiteDataError(`${file}: ${problems}`);
	}
	return resolveSite(r.data, siteId(), true);
}

/** The built-in default site: the platform's web app, as it was before site.json. */
export function defaultSite(): Site {
	return resolveSite({ format: 'pacod-site/1', kind: 'app' }, DEFAULT_SITE_ID, false);
}

/** The site's folder in `SITES_DIR`. */
export function siteDir(): string {
	return join(sitesDir(), siteId());
}

/**
 * This frontend's site. The default site may go without a site.json; any other
 * needs one (and `checkSiteData()` refuses to start without it).
 */
export function site(): Site {
	const id = siteId();
	const required = id !== DEFAULT_SITE_ID;
	if (!sitesDir()) {
		if (required) throw new SiteDataError(`SITE_ID ${id} needs SITES_DIR/${id}/site.json`);
		return defaultSite();
	}
	return read(join(siteDir(), 'site.json'), parseSite, required) ?? defaultSite();
}

// ---------------------------------------------------------------------------
// Paths: redirects, the allow-list
// ---------------------------------------------------------------------------

/**
 * Where the site sends a request, or null. `search` (with its `?`) is kept. A
 * `from` ending in `/*` matches everything beneath it; a `to` ending in `/*` gets
 * the rest of the path. Leading slashes of the rest are collapsed, so
 * `/old//evil.example` cannot turn into the protocol-relative `//evil.example`.
 */
export function redirectFor(
	redirects: readonly SiteRedirect[],
	path: string,
	search: string
): { status: SiteRedirect['status']; location: string } | null {
	const trim = (p: string) => (p.length > 1 ? p.replace(/\/+$/, '') : p);
	for (const r of redirects) {
		let rest = '';
		if (r.from.endsWith('/*')) {
			const base = r.from.slice(0, -1); // keeps its trailing '/'
			if (!path.startsWith(base)) continue;
			rest = path.slice(base.length).replace(/^\/+/, '');
		} else if (trim(path) !== trim(r.from)) {
			continue;
		}
		const location = r.to.endsWith('/*') ? r.to.slice(0, -1) + rest : r.to;
		if (location.startsWith('//')) return null;
		return { status: r.status, location: location + search };
	}
	return null;
}

/**
 * What every site serves, whatever its allow-list: SvelteKit's assets and internal
 * endpoints, the health check, pacod-id's sign-in (and the old sign-in addresses that
 * send there), the API proxy, the page-view beacon, the site's files and the crawler
 * files.
 */
const INFRASTRUCTURE_PATHS: readonly string[] = [
	'/_app/',
	'/internal/',
	'/health',
	'/auth/',
	'/api/',
	'/t/pv',
	'/site-assets/',
	'/robots.txt',
	'/llms.txt',
	'/sitemap.xml',
	'/manifest.webmanifest',
	'/login',
	'/register'
];

/** An entry ending in `/` is a prefix; any other matches itself and what lies beneath it. */
function matches(entry: string, path: string): boolean {
	if (entry.endsWith('/')) return path.startsWith(entry);
	return path === entry || path.startsWith(`${entry}/`);
}

/** Whether the site serves `path` (its own pages, `/`, and the infrastructure). */
export function isAllowedPath(s: Site, path: string): boolean {
	if (s.allowed === null || path === '/') return true;
	return (
		INFRASTRUCTURE_PATHS.some((p) => matches(p, path)) || s.allowed.some((p) => matches(p, path))
	);
}
