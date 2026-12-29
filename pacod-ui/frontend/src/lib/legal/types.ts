// Shared content schema for the localized legal / info documents.
//
// Each page ships a `content.ts` exporting a function of the operator's facts
// (`LegalContext`) that returns a `Record<Locale, LegalDoc>`; a site's own legal
// set (`<SITES_DIR>/<site>/legal/<locale>.json`, `#lib/server/site-data.ts`) has
// the same blocks. The <LegalDocument> component renders a LegalDoc. Prose blocks
// are trusted, hand-authored strings (compiled in, or deployment configuration)
// and may contain simple inline HTML (<a>, <strong>, <code>, <em>); they are
// rendered with {@html}. Anything interactive (the cookie-consent button) is a
// typed block the component renders as real markup — never inject scripts
// through `html`.
import type { Locale } from '#lib/paraglide/runtime.js';

export type { Locale };

/** A paragraph of prose (may contain inline HTML). */
export interface ParagraphBlock {
	k: 'p';
	html: string;
}

/** A bulleted or numbered list; each item may contain inline HTML. */
export interface ListBlock {
	k: 'ul' | 'ol';
	items: string[];
}

/** The highlighted callout box (used for important notices). */
export interface NoteBlock {
	k: 'note';
	html: string;
}

/**
 * A table. `kind: 'cols'` renders `head` as a header row over `rows`.
 * `kind: 'keyval'` renders each row as a <th>label</th><td>value</td> pair
 * (no header row) — used for the contact details table.
 */
export interface TableBlock {
	k: 'table';
	kind: 'cols' | 'keyval';
	head?: string[];
	rows: string[][];
}

/** Renders the cookie-consent "Manage preferences" button (label via Paraglide). */
export interface ManageConsentBlock {
	k: 'manage';
}

export type Block = ParagraphBlock | ListBlock | NoteBlock | TableBlock | ManageConsentBlock;

export interface Section {
	/** Optional <h2> heading for the section. */
	heading?: string;
	blocks: Block[];
}

export interface LegalDoc {
	/** Small kicker above the title, e.g. "Legal" / "About us" / "Contact". */
	eyebrow: string;
	/** Page <h1> and document <title>. */
	title: string;
	/** Intro lead paragraph (plain text). */
	lead: string;
	/** <meta name="description"> for the page head. */
	metaDescription: string;
	/** Optional "Last updated …" line under the lead. */
	updatedLine?: string;
	sections: Section[];
}

export type LocalizedDoc = Record<Locale, LegalDoc>;

/** Labels for the interactive contact form (rendered in +page.svelte). */
export interface ContactFormLabels {
	heading: string;
	nameLabel: string;
	namePlaceholder: string;
	emailLabel: string;
	emailPlaceholder: string;
	messageLabel: string;
	messagePlaceholder: string;
	submit: string;
	/** HTML — includes the mailto link. */
	hint: string;
	/** mailto subject prefix, e.g. "Website enquiry from" */
	subjectPrefix: string;
	/** fallback name when the visitor left the name field blank */
	visitorFallback: string;
}

/**
 * What the compiled documents (routes/(marketing)/<page>/content.ts) are written
 * against: the operator's facts in the shape the old constants module had, so
 * each document is a function of this and its text is unchanged.
 * Built by `#lib/server/legal.ts`.
 */
export interface LegalContext {
	COMPANY: {
		/** The product brand the documents name (the site's name). */
		brand: string;
		eik: string;
		vat: string | null;
		email: string;
		phone: string;
		domain: string;
	};
	legalName: Record<Locale, string>;
	address: Record<Locale, string>;
	jurisdiction: Record<Locale, { city: string; country: string }>;
	businessHours: Record<Locale, string>;
	eikLabel: Record<Locale, string>;
	retention: Record<Locale, { account: string; logs: string; analytics: string; activity: string }>;
	lastUpdated: Record<'terms' | 'privacy' | 'cookies', Record<Locale, string>>;
	/** What the documents cover, e.g. "PACOD (www.example.com)". */
	pacodService: Record<Locale, string>;
	/** `COMPANY.email`, and the phone as a `tel:` target. */
	email: string;
	tel: string;
}
