/**
 * GET /manifest.webmanifest
 *
 * A route rather than a file in `static/`, because the name, the icons, the
 * colours and the start page follow each site (`SITE_NAME`, site.json), so a new
 * deployment needs no new asset.
 */
import { publicSiteConfig } from '#lib/server/site-config.ts';
import { site } from '#lib/server/site.ts';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = ({ url, setHeaders }) => {
	const config = publicSiteConfig(url);
	const start = site().home ?? '/';

	const manifest = {
		name: config.siteName,
		short_name: config.siteName,
		start_url: start,
		scope: '/',
		display: 'standalone',
		// Matches the theme-color meta in the root layout.
		theme_color: config.theme.color,
		background_color: config.theme.background,
		icons: [
			{ src: config.icons.icon192, sizes: '192x192', type: 'image/png' },
			{ src: config.icons.icon512, sizes: '512x512', type: 'image/png' },
			{ src: config.icons.icon512, sizes: '512x512', type: 'image/png', purpose: 'maskable' }
		]
	};

	setHeaders({ 'cache-control': 'public, max-age=3600' });
	return new Response(JSON.stringify(manifest, null, '\t'), {
		status: 200,
		headers: { 'content-type': 'application/manifest+json; charset=utf-8' }
	});
};
