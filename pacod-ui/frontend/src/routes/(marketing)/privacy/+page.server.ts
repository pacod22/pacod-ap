import { getLocale } from '$lib/paraglide/runtime';
import { legalPage } from '$lib/server/legal';
import { privacy } from './content';
import type { PageServerLoad } from './$types';

/** The site's own document, the operator's website (302), or the compiled one — `$lib/server/legal.ts`. */
export const load: PageServerLoad = ({ url }) => legalPage('privacy', getLocale(), url, privacy);
