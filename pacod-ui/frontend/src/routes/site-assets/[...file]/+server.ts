/**
 * GET /site-assets/<file>
 *
 * The site's own files — its icons, its social image — from
 * `<SITES_DIR>/<site>/static/` (site-data.ts `siteAssetFile`), so a site's brand
 * needs no new image build. A path that leaves the folder (`..`, a dotfile, a
 * symlink out) is a 404 like a missing file, and only the types below are served.
 * SVG goes out with a CSP that forbids scripts, so an icon opened on its own cannot
 * run any.
 */
import { readFileSync } from 'node:fs';
import { extname } from 'node:path';
import { error } from '@sveltejs/kit';
import { siteAssetFile } from '#lib/server/site-data.ts';
import type { RequestHandler } from './$types';

const TYPES: Record<string, string> = {
	'.svg': 'image/svg+xml',
	'.png': 'image/png',
	'.jpg': 'image/jpeg',
	'.jpeg': 'image/jpeg',
	'.webp': 'image/webp',
	'.gif': 'image/gif',
	'.ico': 'image/x-icon',
	'.avif': 'image/avif',
	'.json': 'application/json',
	'.txt': 'text/plain; charset=utf-8',
	'.woff2': 'font/woff2'
};

export const GET: RequestHandler = ({ params }) => {
	const type = TYPES[extname(params.file).toLowerCase()];
	const file = type ? siteAssetFile(params.file) : null;
	if (!file) error(404, 'Not found');

	const headers: Record<string, string> = {
		'content-type': type,
		'cache-control': 'public, max-age=86400',
		'x-content-type-options': 'nosniff'
	};
	if (type === 'image/svg+xml') {
		headers['content-security-policy'] = "default-src 'none'; style-src 'unsafe-inline'";
	}
	return new Response(readFileSync(file), { status: 200, headers });
};
