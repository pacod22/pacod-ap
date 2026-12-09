/**
 * The public info & legal pages (/about, /contact, /privacy, /terms, /cookies):
 * where each one's content comes from, in this order —
 *
 *   1. the site's own legal set (`<SITES_DIR>/<site>/legal/<locale>.json`);
 *   2. else a 302 to the operator's website (`LEGAL_PAGES_ORIGIN`), path and query kept;
 *   3. else the compiled document (routes/(marketing)/<page>/content.ts), with the
 *      operator's facts (`operator.json`, else the placeholders).
 *
 * The sitemap leaves out the pages that redirect, and llms.txt links them where
 * they live (`legalHref`).
 */
import { redirect } from '@sveltejs/kit';
import { baseLocale, locales, type Locale } from '$lib/paraglide/runtime';
import { eikLabel, lastUpdated, retention, TERMS_VERSION } from '$lib/legal/company';
import { telHref } from '$lib/legal/operator';
import type { ContactFormLabels, LegalContext, LegalDoc } from '$lib/legal/types';
import { localizedUrl } from '$lib/seo/types';
import { operator, siteLegal, siteLegalDoc } from './site-data';
import { legalPagesOrigin, siteName } from './site-config';

export type LegalPageName = 'about' | 'contact' | 'privacy' | 'terms' | 'cookies';

export const LEGAL_PATHS: Record<LegalPageName, string> = {
	about: '/about',
	contact: '/contact',
	privacy: '/privacy',
	terms: '/terms',
	cookies: '/cookies'
};

/** A compiled document: a function of the operator's facts (content.ts). */
export type Compiled<T> = (ctx: LegalContext) => Record<Locale, T>;

/** The operator's facts in the shape the compiled documents are written against. */
export function legalContext(): LegalContext {
	const op = operator();
	const brand = siteName();
	const service = Object.fromEntries(
		locales.map((l) => [l, `${brand} (www.${op.domain})`])
	) as Record<Locale, string>;
	return {
		COMPANY: {
			brand,
			eik: op.eik,
			vat: op.vat,
			email: op.email,
			phone: op.phone,
			domain: op.domain
		},
		legalName: op.name,
		address: op.address,
		jurisdiction: op.jurisdiction,
		businessHours: op.hours,
		eikLabel,
		retention,
		lastUpdated,
		pacodService: service,
		email: op.email,
		tel: telHref(op.phone)
	};
}

/** Where a page's content comes from now (the site's set is checked in `locale`). */
export function legalSource(
	name: LegalPageName,
	locale: Locale = baseLocale
): 'site' | 'origin' | 'compiled' {
	if (siteLegal(locale)?.set.docs[name]) return 'site';
	return legalPagesOrigin() ? 'origin' : 'compiled';
}

/**
 * A page's document in `locale`, or a 302 to `LEGAL_PAGES_ORIGIN`. Reads
 * `url.search` on every path so SvelteKit re-runs the load when only `?lang=`
 * changes.
 */
export function legalPage(
	name: LegalPageName,
	locale: Locale,
	url: URL,
	compiled: Compiled<LegalDoc>
): { doc: LegalDoc } {
	const search = url.search;
	const own = siteLegalDoc(name, locale);
	if (own) return { doc: own };
	const origin = legalPagesOrigin();
	if (origin) redirect(302, `${origin}${LEGAL_PATHS[name]}${search}`);
	return { doc: compiled(legalContext())[locale] };
}

/** /contact: the document and the message form's labels, from the same source. */
export function contactPage(
	locale: Locale,
	url: URL,
	compiled: Compiled<LegalDoc>,
	compiledForm: Compiled<ContactFormLabels>
): { doc: LegalDoc; form: ContactFormLabels } {
	const { doc } = legalPage('contact', locale, url, compiled);
	const form = siteLegalDoc('contactForm', locale) ?? compiledForm(legalContext())[locale];
	return { doc, form };
}

/** The paths that redirect to the operator's website (left out of the sitemap). */
export function redirectedLegalPaths(): Set<string> {
	return new Set(
		(Object.keys(LEGAL_PATHS) as LegalPageName[])
			.filter((name) => legalSource(name) === 'origin')
			.map((name) => LEGAL_PATHS[name])
	);
}

/** A legal page's URL where it lives: here, or on the operator's website. */
export function legalHref(origin: string, name: LegalPageName, locale: Locale): string {
	const where = legalSource(name, locale) === 'origin' ? legalPagesOrigin() : origin;
	return localizedUrl(where, LEGAL_PATHS[name], locale);
}

/** The Terms' version this site shows: its legal set's, else the compiled one. */
export function termsVersion(): string {
	return siteLegal(baseLocale)?.set.terms_version ?? TERMS_VERSION;
}
