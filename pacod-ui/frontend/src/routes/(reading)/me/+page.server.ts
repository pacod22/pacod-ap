import { redirect } from '@sveltejs/kit';
import type { PageServerLoad } from './$types';
import { identity } from '#lib/server/identity.ts';
import { signInHref } from '#lib/auth-links.ts';

/**
 * The reading app's account page.
 *
 * It names no other agent: no agent list, no newsletter rows (those stay on the
 * main app's account page). The password, the signed-in devices, linked accounts
 * and deleting the account are pacod-id's (`<ID_ISSUER>/account`); the issuer is
 * run-time configuration, so it reaches the page through this load. The quota is
 * the layout's.
 *
 * `handleGuards` already sends an unauthenticated visitor to sign in; this asserts
 * the page's own `data.user` invariant.
 */
export const load: PageServerLoad = async ({ locals, url }) => {
	if (!locals.user) redirect(303, signInHref(url.pathname));
	return { user: locals.user, accountUrl: `${identity().issuer}/account` };
};
