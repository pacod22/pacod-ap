/**
 * The `llms.txt` body (https://llmstxt.org).
 *
 * Markdown for language models: an H1 with the site name, a `>` summary, then
 * `## Section` lists of `- [Title](absolute URL): note`. An `## Optional`
 * section marks what a model may skip when its context is short.
 *
 * Built from the same sources as the pages themselves (`AGENT_PAGES`, the
 * deployment's operator) so a new agent module appears here without touching
 * this file. The info & legal pages are linked where they live (`legal`): here,
 * or on the operator's website (`LEGAL_PAGES_ORIGIN`).
 * English only: the `?lang=en` URLs are linked so a fetcher sending no
 * `Accept-Language` still lands on the text described here.
 */
import { AGENT_PAGES } from '#lib/marketing/agents/index.ts';
import { PLACEHOLDER_OPERATOR, type Operator } from '#lib/legal/operator.ts';
import { localizedUrl } from './types';

export interface LlmsInput {
	/** Canonical origin of this host, no trailing slash. */
	origin: string;
	siteName: string;
	/** One-sentence summary for the `>` line (main site only). */
	summary?: string;
	/** The deployment's operator (default: the compiled placeholders). */
	operator?: Operator;
	/** Absolute URLs of the info & legal pages (default: this origin's, `?lang=en`). */
	legal?: Partial<Record<LegalLink, string>>;
}

export type LegalLink = 'about' | 'contact' | 'privacy' | 'terms' | 'cookies';

const LANGUAGES = 'Bulgarian, English, German and Russian';

function link(title: string, url: string, note: string): string {
	return `- [${title}](${url}): ${note}`;
}

/** The site's legal documents. */
function legalSection(href: (page: LegalLink) => string): string[] {
	return [
		'## Optional',
		'',
		link('Privacy Policy', href('privacy'), 'How personal data is processed.'),
		link('Terms and Conditions', href('terms'), 'Terms of use of the service.'),
		link('Cookie Policy', href('cookies'), 'Cookies and consent categories.')
	];
}

/** www.pacod.io */
export function mainLlmsTxt({
	origin,
	siteName,
	summary,
	operator = PLACEHOLDER_OPERATOR,
	legal = {}
}: LlmsInput): string {
	const href = (page: LegalLink) => legal[page] ?? localizedUrl(origin, `/${page}`, 'en');
	const where = operator.jurisdiction.en;
	const agents = Object.values(AGENT_PAGES).map((agent) =>
		link(
			agent.doc.en.title,
			localizedUrl(origin, `/agents/${agent.slug}`, 'en'),
			agent.doc.en.metaDescription
		)
	);

	return [
		`# ${siteName}`,
		'',
		`> ${summary ?? `${siteName} is a platform for building and running specialist AI agents.`}`,
		'',
		`${siteName} is a platform for building and running specialist AI agents. Each agent is grounded in its own curated knowledge base and a table of exact reference facts; answers are retrieved from source documents and cite what they rest on. Agents are configured in a visual editor and improve through a review loop. They are an information service, not professional advice. The interface is available in ${LANGUAGES}; every public page also exists at \`?lang=bg\`, \`?lang=de\` and \`?lang=ru\`. Using an agent requires an account.`,
		'',
		`${siteName} is operated by ${operator.name.en}, ${where.city}, ${where.country}. Contact: ${operator.email}.`,
		'',
		'## Agents',
		'',
		...agents,
		'',
		'## Company',
		'',
		link('About', href('about'), `Mission, approach and the company behind ${siteName}.`),
		link('Contact', href('contact'), 'How to reach the team.'),
		'',
		...legalSection(href),
		''
	].join('\n');
}

/** A reading site (site.json `kind: reading`), when its site.json has no `seo.llms_md`. */
export function readingLlmsTxt({
	origin,
	siteName,
	summary,
	operator = PLACEHOLDER_OPERATOR,
	legal = {}
}: LlmsInput): string {
	const where = operator.jurisdiction.en;
	const has = (page: LegalLink) => Boolean(legal[page]);
	const optional = (['privacy', 'terms', 'cookies'] as const).filter(has).map((page) =>
		link(
			{ privacy: 'Privacy Policy', terms: 'Terms and Conditions', cookies: 'Cookie Policy' }[page],
			legal[page]!,
			{
				privacy: 'How personal data is processed.',
				terms: 'Terms of use of the service.',
				cookies: 'Cookies and consent categories.'
			}[page]
		)
	);
	return [
		`# ${siteName}`,
		'',
		`> ${summary ?? `${siteName} reads photographs: you take the photos it asks for, ask a question if you like, and receive a written reading.`}`,
		'',
		`A reading needs an account. ${siteName} is operated by ${operator.name.en}, ${where.city}, ${where.country}. Contact: ${operator.email}.`,
		'',
		'## Start',
		'',
		link(siteName, localizedUrl(origin, '/read', 'en'), 'The entrance: choose a reading.'),
		...(has('about') ? [link('About', legal.about!, `What ${siteName} is.`)] : []),
		...(has('contact') ? [link('Contact', legal.contact!, 'How to reach us.')] : []),
		...(optional.length ? ['', '## Optional', '', ...optional] : []),
		''
	].join('\n');
}
