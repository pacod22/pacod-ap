import { getLocale } from '#lib/paraglide/runtime.js';
import { contactPage } from '#lib/server/legal.ts';
import { contact, contactForm } from './content';
import type { PageServerLoad } from './$types';

/** The site's own document, the operator's website (302), or the compiled one — `#lib/server/legal.ts`. */
export const load: PageServerLoad = ({ url }) =>
	contactPage(getLocale(), url, contact, contactForm);
