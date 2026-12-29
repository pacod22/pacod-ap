/**
 * GET /robots.txt
 *
 * `SITE_INDEXING_ENABLED=false` turns this into a blanket `Disallow: /`. That is
 * the guard for the local stack and any staging host — an accidentally indexed
 * staging copy competes with production for the same content.
 *
 * Per site: an app site keeps the platform's private prefixes away from crawlers,
 * a reading site its own (`#lib/seo/routes.ts`); a site.json `seo.robots_disallow`
 * adds to either.
 */
import { indexingEnabled, siteUrl } from '#lib/server/site-config.ts';
import { site } from '#lib/server/site.ts';
import { DISALLOWED_PREFIXES, READING_DISALLOWED_PREFIXES } from '#lib/seo/routes.ts';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = ({ url, setHeaders }) => {
	const origin = siteUrl(url);
	const s = site();

	const lines: string[] = ['User-agent: *'];

	if (!indexingEnabled()) {
		lines.push('Disallow: /');
	} else {
		const base = s.kind === 'reading' ? READING_DISALLOWED_PREFIXES : DISALLOWED_PREFIXES;
		for (const prefix of new Set([...base, ...s.robotsDisallow])) {
			lines.push(`Disallow: ${prefix}`);
		}
		lines.push('', `Sitemap: ${origin}/sitemap.xml`, `# LLM summary: ${origin}/llms.txt`);
	}

	setHeaders({ 'cache-control': 'public, max-age=3600' });
	return new Response(lines.join('\n') + '\n', {
		status: 200,
		headers: { 'content-type': 'text/plain; charset=utf-8' }
	});
};
