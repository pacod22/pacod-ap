import { renderSVG } from 'uqr';
import type { PageServerLoad } from './$types';
import { logger } from '#lib/server/logger.ts';
import { site } from '#lib/server/site.ts';
import { absoluteUrl, siteText } from '#lib/server/site-config.ts';
import { PublicAppInfoSchema, type PublicAppInfo } from '#lib/features/app-releases/public.ts';

/**
 * "Get the app" (/app): the platform's Android app — the current test build
 * (admin → App releases) now, the store listings later.
 *
 * PUBLIC: a signed-out visitor sees what is on offer and a sign-in link; only the
 * APK itself needs a session, and the backend's download route is what enforces
 * that. On a reading site it is one of the site's own pages (READING_SITE_PATHS).
 *
 * The info call is best-effort — a backend blip shows "not available yet" rather
 * than an error page.
 */
export const load: PageServerLoad = async ({ locals, url, setHeaders }) => {
	// Live: the current build and its download change with every publish
	// ((marketing)/+layout.server.ts leaves this page's cache-control to it).
	setHeaders({ 'cache-control': 'private, no-cache' });
	let info: PublicAppInfo | null = null;
	try {
		const res = await locals.apiFetch('/api/v1/public/app-releases/current');
		if (res.ok) {
			info = PublicAppInfoSchema.parse(await res.json());
		} else {
			logger.warn('app_page.info_failed', { request_id: locals.rid, status: res.status });
		}
	} catch (e) {
		logger.warn('app_page.info_error', { request_id: locals.rid, error: String(e) });
	}

	// The QR encodes this PAGE, not the file: the phone has to sign in too, and a
	// page URL keeps working across releases. The configured SITE_URL (the same
	// origin the canonical uses) wins over the request origin. Rendered here so no
	// QR code ships to the browser bundle; the SVG is ours (safe for {@html}). The
	// site's theme colour on its background, as on its manifest.
	const pageUrl = absoluteUrl('/app', url);
	const theme = site().theme;
	const qrSvg = renderSVG(pageUrl, {
		border: 1,
		pixelSize: 8,
		whiteColor: theme.background,
		blackColor: theme.color
	});

	return {
		info,
		signedIn: !!locals.user,
		pageUrl,
		qrSvg,
		// The site's own wording (site.json `texts`), else the page's neutral text.
		texts: {
			description: siteText('app.description'),
			eyebrow: siteText('app.eyebrow'),
			heading: siteText('app.heading'),
			lead: siteText('app.lead')
		}
	};
};
