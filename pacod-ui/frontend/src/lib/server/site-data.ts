/**
 * A deployment's data about itself, from a mounted directory (`SITES_DIR`).
 *
 *   <SITES_DIR>/operator.json               the operator (`pacod-operator/1`), installation-wide
 *   <SITES_DIR>/<site>/legal/<locale>.json  a site's own legal documents (`pacod-legal/1`)
 *
 * `<site>` is `SITE_ID` (default `pacod`). Without `SITES_DIR` nothing here is read:
 * the compiled placeholders (`$lib/legal/company.ts`) and documents stand in, as
 * they always did.
 *
 * **Fail closed.** With `SITES_DIR` set, the directory and `operator.json` must
 * exist and be valid, and every legal file must be valid: `checkSiteData()` runs
 * at server start (hooks.server.ts) and stops the server with a message naming the
 * file — a missing mount must never quietly show the placeholder operator on a
 * live site. Files are read at request time and cached until they change (mtime);
 * a file that turns invalid after start keeps serving its last good version, with
 * an error in the log.
 *
 * **Trust.** The HTML in a legal set's blocks is rendered as is (`{@html}`): it is
 * deployment configuration, like the CSP hosts, not user content. The operator's
 * values go into those documents too, so they may not contain `<`, `>`, `"` or
 * a backtick.
 *
 * **Tokens.** A legal set's texts may name the operator and the site instead of
 * repeating them: `{operator.name}`, `{operator.eik}`, `{operator.eik_label}`,
 * `{operator.vat}`, `{operator.email}`, `{operator.phone}`, `{operator.tel}`,
 * `{operator.address}`, `{operator.city}`, `{operator.country}`,
 * `{operator.hours}`, `{operator.domain}`, `{site.name}`, `{site.service}`,
 * `{updated.privacy|terms|cookies}` and `{retention.account|logs|analytics|activity}`.
 * Values are in the file's language; in an HTML field they are HTML-escaped. An
 * unknown token is an error.
 */
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { env } from '$env/dynamic/private';
import { z } from 'zod';
import { baseLocale, locales, type Locale } from '$lib/paraglide/runtime';
import { eikLabel, retention } from '$lib/legal/company';
import { PLACEHOLDER_OPERATOR, telHref, type Operator } from '$lib/legal/operator';
import type { ContactFormLabels, LegalDoc } from '$lib/legal/types';
import { logger } from './logger';
import { legalPagesOrigin, siteName, siteUrl } from './site-config';

export class SiteDataError extends Error {
	override name = 'SiteDataError';
}

export const DEFAULT_SITE_ID = 'pacod';
const SITE_ID = /^[a-z0-9][a-z0-9-]{0,15}$/;
const LANG = /^[a-z]{2}(-[A-Za-z]{2,4})?$/;

/** The mounted data directory, or '' (none: compiled defaults). */
export function sitesDir(): string {
	return (env.SITES_DIR ?? '').trim();
}

/** This frontend's site in `SITES_DIR` (`SITE_ID`, default `pacod`). */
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

// ---------------------------------------------------------------------------
// Schemas
// ---------------------------------------------------------------------------

const NO_MARKUP = /^[^<>"`]*$/;
const plain = (max: number) =>
	z.string().trim().max(max).regex(NO_MARKUP, 'may not contain <, >, " or a backtick');
const filled = (max: number) => plain(max).min(1);
const nonEmpty = <T extends Record<string, unknown>>(value: T) => Object.keys(value).length > 0;
const localized = <T extends z.ZodTypeAny>(item: T) =>
	z
		.record(z.string().regex(LANG, 'a language code'), item)
		.refine(nonEmpty, 'at least one language');

const OperatorFile = z
	.object({
		format: z.literal('pacod-operator/1'),
		name: localized(filled(200)),
		eik: filled(32),
		vat: plain(32).nullable().optional(),
		email: z.string().trim().email().max(200),
		phone: plain(40).optional(),
		address: localized(filled(300)),
		jurisdiction: localized(z.object({ city: filled(100), country: filled(100) }).strict()),
		country_code: z
			.string()
			.regex(/^[A-Z]{2}$/, 'ISO 3166-1 alpha-2, e.g. BG')
			.optional(),
		domain: z
			.string()
			.trim()
			.regex(/^(?=.{1,253}$)([a-z0-9-]+\.)+[a-z]{2,}$/i, 'a domain name, e.g. example.com'),
		hours: localized(filled(200)).optional()
	})
	.strict();

const text = z.string().max(2000);
const html = z.string().max(20000);
const BlockSchema = z.discriminatedUnion('k', [
	z.object({ k: z.literal('p'), html }).strict(),
	z.object({ k: z.literal('note'), html }).strict(),
	z.object({ k: z.literal('ul'), items: z.array(html) }).strict(),
	z.object({ k: z.literal('ol'), items: z.array(html) }).strict(),
	z
		.object({
			k: z.literal('table'),
			kind: z.enum(['cols', 'keyval']),
			head: z.array(html).optional(),
			rows: z.array(z.array(html))
		})
		.strict(),
	z.object({ k: z.literal('manage') }).strict()
]);
const DocSchema = z
	.object({
		eyebrow: text,
		title: text,
		lead: text,
		metaDescription: text,
		updatedLine: text.optional(),
		sections: z.array(z.object({ heading: text.optional(), blocks: z.array(BlockSchema) }).strict())
	})
	.strict();
const FormSchema = z
	.object({
		heading: text,
		nameLabel: text,
		namePlaceholder: text,
		emailLabel: text,
		emailPlaceholder: text,
		messageLabel: text,
		messagePlaceholder: text,
		submit: text,
		hint: html,
		subjectPrefix: text,
		visitorFallback: text
	})
	.strict();

const LegalSetFile = z
	.object({
		format: z.literal('pacod-legal/1'),
		/** The Terms' version; pacod-id's realm records the same value with each consent. */
		terms_version: z.string().regex(/^[A-Za-z0-9._-]{1,64}$/, 'letters, digits, . _ -'),
		/** The documents' "last updated" dates, as shown (in this file's language). */
		updated: z.object({ privacy: text, terms: text, cookies: text }).strict(),
		/** `{site.name}` / `{site.service}` in this language (default: SITE_NAME, "<name> (<host>)"). */
		site: z.object({ name: text.optional(), service: text.optional() }).strict().optional(),
		docs: z
			.object({
				privacy: DocSchema,
				terms: DocSchema,
				cookies: DocSchema,
				contact: DocSchema,
				contactForm: FormSchema,
				about: DocSchema.optional()
			})
			.strict()
	})
	.strict();

export type LegalSet = z.infer<typeof LegalSetFile>;
export type LegalDocName = keyof LegalSet['docs'];

// The fields rendered as HTML ({@html}); every other string is text.
const HTML_KEYS = new Set(['html', 'items', 'head', 'rows', 'hint']);

const TOKEN = /\{(operator|site|updated|retention)\.([a-z_]+)\}/g;
export const TOKENS: Record<string, readonly string[]> = {
	operator: [
		'name',
		'eik',
		'eik_label',
		'vat',
		'email',
		'phone',
		'tel',
		'address',
		'city',
		'country',
		'hours',
		'domain'
	],
	site: ['name', 'service'],
	updated: ['privacy', 'terms', 'cookies'],
	retention: ['account', 'logs', 'analytics', 'activity']
};

/** Every string of a value, with its path and whether it is rendered as HTML. */
function* strings(
	value: unknown,
	path: string,
	isHtml = false
): Generator<[string, string, boolean]> {
	if (typeof value === 'string') yield [value, path, isHtml];
	else if (Array.isArray(value)) {
		for (const [i, item] of value.entries()) yield* strings(item, `${path}[${i}]`, isHtml);
	} else if (value && typeof value === 'object') {
		for (const [k, item] of Object.entries(value)) {
			yield* strings(item, path ? `${path}.${k}` : k, isHtml || HTML_KEYS.has(k));
		}
	}
}

function zodProblems(err: z.ZodError): string {
	return err.issues
		.slice(0, 5)
		.map((i) => `${i.path.join('.') || '(top)'}: ${i.message}`)
		.join('; ');
}

function parseOperator(raw: unknown, file: string): Operator {
	const r = OperatorFile.safeParse(raw);
	if (!r.success) throw new SiteDataError(`${file}: ${zodProblems(r.error)}`);
	const o = r.data;
	const each = <T>(map: Record<string, T>): Record<Locale, T> =>
		Object.fromEntries(locales.map((l) => [l, pick(map, l)])) as Record<Locale, T>;
	return {
		name: each(o.name),
		eik: o.eik,
		vat: o.vat ?? null,
		email: o.email,
		phone: o.phone ?? '',
		address: each(o.address),
		jurisdiction: each(o.jurisdiction),
		countryCode: o.country_code ?? '',
		domain: o.domain,
		hours: each(o.hours ?? { en: '' })
	};
}

function parseLegalSet(raw: unknown, file: string): LegalSet {
	const r = LegalSetFile.safeParse(raw);
	if (!r.success) throw new SiteDataError(`${file}: ${zodProblems(r.error)}`);
	for (const [value, path] of strings(r.data.docs, 'docs')) {
		for (const [token, ns, name] of value.matchAll(TOKEN)) {
			if (!TOKENS[ns].includes(name))
				throw new SiteDataError(`${file}: ${path}: unknown token ${token}`);
		}
	}
	return r.data;
}

/** A localized value: the locale, else English, else any. */
function pick<T>(map: Record<string, T>, locale: string): T {
	return map[locale] ?? map.en ?? (Object.values(map)[0] as T);
}

// ---------------------------------------------------------------------------
// Files, cached until they change
// ---------------------------------------------------------------------------

interface Entry {
	mtimeMs: number;
	size: number;
	value: unknown;
	/** The mtime an error was last logged for, so a bad file logs once. */
	loggedBadMtime?: number;
}
const cache = new Map<string, Entry>();

function isMissing(err: unknown): boolean {
	return (err as NodeJS.ErrnoException)?.code === 'ENOENT';
}

/** The parsed file, or null when it does not exist. Throws SiteDataError when invalid. */
function readStrict<T>(file: string, parse: (raw: unknown, file: string) => T): T | null {
	let st;
	try {
		st = statSync(file);
	} catch (err) {
		if (isMissing(err)) return null;
		throw new SiteDataError(`${file}: ${(err as Error).message}`);
	}
	const hit = cache.get(file);
	if (hit && hit.mtimeMs === st.mtimeMs && hit.size === st.size) return hit.value as T;
	let raw: unknown;
	try {
		raw = JSON.parse(readFileSync(file, 'utf-8'));
	} catch (err) {
		throw new SiteDataError(`${file}: not valid JSON (${(err as Error).message})`);
	}
	const value = parse(raw, file);
	cache.set(file, { mtimeMs: st.mtimeMs, size: st.size, value });
	return value;
}

/**
 * Request-time read: a file that turned invalid (or vanished, when `required`)
 * since it was last good keeps its last good value, logged once per change.
 */
function read<T>(
	file: string,
	parse: (raw: unknown, file: string) => T,
	required: boolean
): T | null {
	try {
		const value = readStrict(file, parse);
		if (value === null && required) throw new SiteDataError(`${file}: missing`);
		if (value === null) cache.delete(file);
		return value;
	} catch (err) {
		const last = cache.get(file);
		if (!last) throw err;
		let mtime = -1;
		try {
			mtime = statSync(file).mtimeMs;
		} catch {
			/* gone */
		}
		if (last.loggedBadMtime !== mtime) {
			last.loggedBadMtime = mtime;
			logger.error('site_data.invalid_kept_last_good', { file, error: String(err) });
		}
		return last.value as T;
	}
}

function legalDir(): string {
	return join(sitesDir(), siteId(), 'legal');
}

/** The locales the site's legal set has a file for (sorted), or [] when it has none. */
function legalLocales(): Locale[] {
	if (!sitesDir()) return [];
	let names: string[];
	try {
		names = readdirSync(legalDir());
	} catch (err) {
		if (isMissing(err)) return [];
		throw err;
	}
	return names
		.filter((n) => n.endsWith('.json'))
		.map((n) => n.slice(0, -'.json'.length))
		.filter((l): l is Locale => (locales as readonly string[]).includes(l))
		.sort();
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------

/** The deployment's operator: `operator.json`, or the compiled placeholders without `SITES_DIR`. */
export function operator(): Operator {
	if (!sitesDir()) return PLACEHOLDER_OPERATOR;
	return read(join(sitesDir(), 'operator.json'), parseOperator, true) as Operator;
}

export interface SiteLegal {
	/** The language of the file served (the asked one, else English, else the first). */
	locale: Locale;
	set: LegalSet;
}

/** The site's legal set in `locale` (or its fallback), or null when the site has none. */
export function siteLegal(locale: Locale): SiteLegal | null {
	const have = legalLocales();
	if (!have.length) return null;
	const chosen = have.includes(locale)
		? locale
		: have.includes(baseLocale)
			? baseLocale
			: have.includes('en' as Locale)
				? ('en' as Locale)
				: have[0];
	const set = read(join(legalDir(), `${chosen}.json`), parseLegalSet, false);
	return set ? { locale: chosen, set } : null;
}

function escapeHtml(value: string): string {
	return value
		.replace(/&/g, '&amp;')
		.replace(/</g, '&lt;')
		.replace(/>/g, '&gt;')
		.replace(/"/g, '&quot;')
		.replace(/'/g, '&#39;');
}

/** The token values of one legal file. */
export function tokenValues(legal: SiteLegal, op: Operator): Record<string, string> {
	const l = legal.locale;
	const name = legal.set.site?.name || siteName();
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

/** Fill a document's tokens: raw in text, HTML-escaped in HTML. */
export function fillTokens<T>(value: T, values: Record<string, string>, isHtml = false): T {
	if (typeof value === 'string') {
		return value.replace(TOKEN, (all, ns: string, name: string) => {
			const v = values[`${ns}.${name}`];
			if (v === undefined) return all;
			return isHtml ? escapeHtml(v) : v;
		}) as T;
	}
	if (Array.isArray(value)) return value.map((item) => fillTokens(item, values, isHtml)) as T;
	if (value && typeof value === 'object') {
		return Object.fromEntries(
			Object.entries(value).map(([k, item]) => [
				k,
				fillTokens(item, values, isHtml || HTML_KEYS.has(k))
			])
		) as T;
	}
	return value;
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

export interface SiteDataSummary {
	site: string;
	sitesDir: string;
	operator: 'file' | 'placeholder';
	legal: Locale[];
	termsVersion: string | null;
	legalOrigin: string;
}

/**
 * Server start: everything this frontend will read must be there and valid.
 * Throws SiteDataError naming the file (hooks.server.ts lets it stop the server).
 */
export function checkSiteData(): SiteDataSummary {
	const site = siteId();
	const origin = legalPagesOrigin();
	const dir = sitesDir();
	const summary: SiteDataSummary = {
		site,
		sitesDir: dir,
		operator: 'placeholder',
		legal: [],
		termsVersion: null,
		legalOrigin: origin
	};
	if (!dir) return summary;

	let st;
	try {
		st = statSync(dir);
	} catch {
		st = null;
	}
	if (!st?.isDirectory()) {
		throw new SiteDataError(`SITES_DIR ${dir}: not a directory (is the volume mounted?)`);
	}
	const op = join(dir, 'operator.json');
	if (!readStrict(op, parseOperator)) {
		throw new SiteDataError(`${op}: missing (SITES_DIR needs the operator)`);
	}
	summary.operator = 'file';

	let names: string[] = [];
	try {
		names = readdirSync(legalDir()).filter((n) => n.endsWith('.json'));
	} catch (err) {
		if (!isMissing(err)) throw new SiteDataError(`${legalDir()}: ${(err as Error).message}`);
	}
	for (const n of names.sort()) {
		const file = join(legalDir(), n);
		const locale = n.slice(0, -'.json'.length);
		if (!(locales as readonly string[]).includes(locale)) {
			throw new SiteDataError(`${file}: not one of the app's languages (${locales.join(', ')})`);
		}
		const set = readStrict(file, parseLegalSet) as LegalSet;
		if (summary.termsVersion && summary.termsVersion !== set.terms_version) {
			throw new SiteDataError(
				`${file}: terms_version ${set.terms_version}, but the other languages say ${summary.termsVersion}`
			);
		}
		summary.termsVersion = set.terms_version;
		summary.legal.push(locale as Locale);
	}
	return summary;
}
