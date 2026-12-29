/**
 * GET /llms.txt
 *
 * Markdown summary for language models — see `#lib/seo/llms.ts`.
 *
 * 404 when `SITE_INDEXING_ENABLED=false`, matching `robots.txt`: a staging host
 * must not describe itself to crawlers.
 *
 * Per site: a site.json `seo.llms_md` is the whole file (`{origin}` and
 * `{site.name}` filled in); else an app site describes the platform and a reading
 * site its reading app. Legal pages are linked where they live, and left out where
 * the site has none.
 */
import { error } from '@sveltejs/kit';
import { indexingEnabled, publicSiteConfig } from '#lib/server/site-config.ts';
import {
	LEGAL_PATHS,
	legalContext,
	legalHref,
	siteLegalDoc,
	type LegalPageName
} from '#lib/server/legal.ts';
import { operator } from '#lib/server/site-data.ts';
import { site } from '#lib/server/site.ts';
import { mainLlmsTxt, readingLlmsTxt } from '#lib/seo/llms.ts';
import { about } from '../(marketing)/about/content';
import type { RequestHandler } from './$types';

export const GET: RequestHandler = ({ url, setHeaders }) => {
	if (!indexingEnabled()) error(404, 'Not found');

	const s = site();
	const config = publicSiteConfig(url, 'en');
	let body: string;
	if (s.llmsMd) {
		body = s.llmsMd
			.replaceAll('{origin}', config.siteUrl)
			.replaceAll('{site.name}', config.siteName);
	} else {
		const pages = Object.keys(LEGAL_PATHS) as LegalPageName[];
		const legal = Object.fromEntries(
			pages.flatMap((p) => {
				const href = legalHref(config.siteUrl, p, 'en');
				return href ? [[p, href]] : [];
			})
		);
		const own = siteLegalDoc('about', 'en')?.metaDescription;
		const input = {
			origin: config.siteUrl,
			siteName: config.siteName,
			operator: operator(),
			legal
		};
		body =
			s.kind === 'reading'
				? readingLlmsTxt({ ...input, summary: own })
				: mainLlmsTxt({ ...input, summary: own ?? about(legalContext()).en.metaDescription });
	}

	setHeaders({ 'cache-control': 'public, max-age=3600' });
	return new Response(body, {
		status: 200,
		headers: { 'content-type': 'text/plain; charset=utf-8' }
	});
};
