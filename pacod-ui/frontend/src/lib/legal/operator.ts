// The operator of a deployment: the legal entity behind it (the data controller
// in the Privacy Policy, the contracting party in the Terms), shown in every
// footer, the JSON-LD, llms.txt and the legal pages.
//
// A deployment states it in `<SITES_DIR>/operator.json` (read on the server,
// `#lib/server/site-data.ts`), and the root layout hands it to every page as
// `data.operator`. Without one, the compiled placeholders of `./company.ts` stand
// in, as before. Client-safe: no server imports.
import type { Locale } from '#lib/paraglide/runtime.js';
import { COMPANY, address, businessHours, eikLabel, jurisdiction, legalName } from './company';

export interface Operator {
	/** Registered entity name per locale. */
	name: Record<Locale, string>;
	/** Registration number (Bulgaria: ЕИК). */
	eik: string;
	/** VAT number, or null when not VAT-registered. */
	vat: string | null;
	email: string;
	/** Human-grouped; '' when there is none. */
	phone: string;
	address: Record<Locale, string>;
	/** City / country of the governing-law and jurisdiction clauses. */
	jurisdiction: Record<Locale, { city: string; country: string }>;
	/** ISO 3166-1 alpha-2 of the registered address; '' when not stated. */
	countryCode: string;
	/** The operator's own domain (e.g. its sign-in service lives at `id.<domain>`). */
	domain: string;
	/** Support hours per locale; '' when not stated. */
	hours: Record<Locale, string>;
}

/** The compiled placeholders: what a deployment without `operator.json` shows. */
export const PLACEHOLDER_OPERATOR: Operator = {
	name: legalName,
	eik: COMPANY.eik,
	vat: COMPANY.vat,
	email: COMPANY.email,
	phone: COMPANY.phone,
	address,
	jurisdiction,
	countryCode: 'BG',
	domain: COMPANY.domain,
	hours: businessHours
};

/** A phone number as a `tel:` target (no spaces). */
export function telHref(phone: string): string {
	return phone.replace(/\s/g, '');
}

/**
 * One-line identification for site footers (imprint):
 * "Example Operator Ltd (Примерен Оператор ЕООД) · ЕИК 000000000 · Sofia, Bulgaria".
 */
export function companyLine(op: Operator, locale: Locale): string {
	return `${op.name[locale]} · ${eikLabel[locale]} ${op.eik} · ${op.address[locale]}`;
}

/** `data.operator` from the root layout, or the placeholders when a page has none. */
export function operatorOf(data: Record<string, unknown> | null | undefined): Operator {
	return (data?.operator as Operator | undefined) ?? PLACEHOLDER_OPERATOR;
}
