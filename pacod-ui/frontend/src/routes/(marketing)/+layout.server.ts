import { LEGAL_PATHS, legalSource, type LegalPageName } from '$lib/server/legal';
import type { LayoutServerLoad } from './$types';

/**
 * The public info & legal pages. `legalLinks`: the pages that resolve on this
 * site (its own, the compiled ones, or redirected to the operator's website) — a
 * reading site without one of them links nothing there.
 */
export const load: LayoutServerLoad = async ({ setHeaders }) => {
	// Hand-authored content; let a CDN / the edge keep it for a few minutes
	// (`Vary: Cookie` from the hooks keeps a signed-in render out of the shared
	// copy for anonymous visitors).
	setHeaders({ 'cache-control': 'public, max-age=0, s-maxage=600, stale-while-revalidate=60' });
	const pages = Object.keys(LEGAL_PATHS) as LegalPageName[];
	return {
		legalLinks: pages.filter((p) => legalSource(p) !== 'none').map((p) => LEGAL_PATHS[p])
	};
};
