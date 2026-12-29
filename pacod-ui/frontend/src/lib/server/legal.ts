/**
 * The public info & legal pages (/about, /contact, /privacy, /terms, /cookies):
 * where each one's content comes from, in this order —
 *
 *   1. the site's own legal set (`<SITES_DIR>/<site>/legal/<locale>.json`);
 *   2. else a 302 to the operator's website (the site's `legal.origin`, else
 *      `LEGAL_PAGES_ORIGIN`), path and query kept;
 *   3. else, on an `app` site, the compiled document (routes/(marketing)/<page>/content.ts)
 *      with the operator's facts (`operator.json`, else the placeholders). The compiled
 *      documents describe the platform, so a `reading` site never shows them: the
 *      page is a 404 there.
 *
 * The sitemap and llms.txt list only the pages served here (`servedLegalPaths`),
 * and llms.txt links each where it lives (`legalHref`).
 */
import { error, redirect } from '@sveltejs/kit';
import { baseLocale, locales, type Locale } from '#lib/paraglide/runtime.js';
import { eikLabel, lastUpdated, retention, TERMS_VERSION } from '#lib/legal/company.ts';
import { telHref, type Operator } from '#lib/legal/operator.ts';
import type { ContactFormLabels, LegalContext, LegalDoc } from '#lib/legal/types.ts';
import { localizedUrl } from '#lib/seo/types.ts';
import {
	fillTokens,
	operator,
	pick,
	siteLegal,
	type LegalDocName,
	type SiteLegal
} from './site-data';
import { site } from './site';
import { legalPagesOrigin, siteName, siteUrl } from './site-config';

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
	const brand = siteName(baseLocale);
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

/** The token values of one legal file (site-data.ts lists the tokens). */
export function tokenValues(legal: SiteLegal, op: Operator): Record<string, string> {
	const l = legal.locale;
	const name = legal.set.site?.name || siteName(l);
	let host = '';
	try {
		host = new URL(siteUrl()).host;
	} catch {
		/* no site URL */
	}
	const r = pick(retention, l);
	return {
		'operator.name': op.name[l],
		'operator.eik': op.eik,
		'operator.eik_label': pick(eikLabel, l),
		'operator.vat': op.vat ?? '',
		'operator.email': op.email,
		'operator.phone': op.phone,
		'operator.tel': telHref(op.phone),
		'operator.address': op.address[l],
		'operator.city': op.jurisdiction[l].city,
		'operator.country': op.jurisdiction[l].country,
		'operator.hours': op.hours[l],
		'operator.domain': op.domain,
		'site.name': name,
		'site.service': legal.set.site?.service || (host ? `${name} (${host})` : name),
		'updated.privacy': legal.set.updated.privacy,
		'updated.terms': legal.set.updated.terms,
		'updated.cookies': legal.set.updated.cookies,
		'retention.account': r.account,
		'retention.logs': r.logs,
		'retention.analytics': r.analytics,
		'retention.activity': r.activity
	};
}

/** One document of the site's set, filled, or null when the site has none (or no such one). */
export function siteLegalDoc(
	name: Exclude<LegalDocName, 'contactForm'>,
	locale: Locale
): LegalDoc | null;
export function siteLegalDoc(name: 'contactForm', locale: Locale): ContactFormLabels | null;
export function siteLegalDoc(
	name: LegalDocName,
	locale: Locale
): LegalDoc | ContactFormLabels | null {
	const legal = siteLegal(locale);
	const doc = legal?.set.docs[name];
	if (!legal || !doc) return null;
	return fillTokens(doc, tokenValues(legal, operator())) as LegalDoc | ContactFormLabels;
}

/** Where a page's content comes from now (the site's set is checked in `locale`). */
export function legalSource(
	name: LegalPageName,
	locale: Locale = baseLocale
): 'site' | 'origin' | 'compiled' | 'none' {
	if (siteLegal(locale)?.set.docs[name]) return 'site';
	if (legalPagesOrigin()) return 'origin';
	return site().kind === 'app' ? 'compiled' : 'none';
}

/**
 * A page's document in `locale`, or a 302 to the operator's website, or a 404 (a
 * reading site without the document). Reads `url.search` on every path so
 * SvelteKit re-runs the load when only `?lang=` changes.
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
	if (origin) redirect(302, `${origin}${LEGAL_PATHS[name]}${search}`, { external: true });
	if (site().kind !== 'app') error(404, 'Not found');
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

const PAGES = Object.keys(LEGAL_PATHS) as LegalPageName[];

/** The legal pages this host renders itself (not redirected elsewhere, not missing). */
export function servedLegalPaths(): Set<string> {
	return new Set(
		PAGES.filter((name) => ['site', 'compiled'].includes(legalSource(name))).map(
			(name) => LEGAL_PATHS[name]
		)
	);
}

/** The legal pages this host does not render (redirected, or missing): not in a sitemap. */
export function unservedLegalPaths(): Set<string> {
	const served = servedLegalPaths();
	return new Set(PAGES.map((name) => LEGAL_PATHS[name]).filter((p) => !served.has(p)));
}

/** A legal page's URL where it lives (here, or on the operator's website), or null: nowhere. */
export function legalHref(origin: string, name: LegalPageName, locale: Locale): string | null {
	const source = legalSource(name, locale);
	if (source === 'none') return null;
	const where = source === 'origin' ? legalPagesOrigin() : origin;
	return localizedUrl(where, LEGAL_PATHS[name], locale);
}

/** The Terms' version this site shows: its legal set's, else the compiled one. */
export function termsVersion(): string {
	return siteLegal(baseLocale)?.set.terms_version ?? TERMS_VERSION;
}
