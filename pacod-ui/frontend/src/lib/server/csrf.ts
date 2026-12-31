/**
 * The check against cross-site form posts, which SvelteKit would make itself, before any hook
 * (`runtime/server/csrf.js` of @sveltejs/kit). Its list of trusted origins is fixed when the
 * image is built, and one origin has to be trusted that only the running server knows: pacod-id's
 * back-channel logout is a server-to-server form POST that carries the issuer (`ID_ISSUER`) as
 * its Origin. So vite.config.ts switches SvelteKit's check off (`trustedOrigins: ['*']`) and
 * hooks.server.ts makes this one, the first thing after the request logger: one image serves
 * every installation, whatever its issuer.
 *
 * The rule is SvelteKit's: a request that a page of another site can send without asking first (a
 * CORS preflight) must come from this site's own origin. The issuer is trusted on the logout's
 * path alone. SvelteKit still checks its remote functions itself, whatever trustedOrigins says.
 */

/** Where `@pacod/id-sveltekit` serves pacod-id's back-channel logout. */
export const BACKCHANNEL_LOGOUT_PATH = '/auth/backchannel-logout';

const CHANGING_METHODS = new Set(['POST', 'PUT', 'PATCH', 'DELETE']);

/** The content types a page may send to another site without a preflight, and SvelteKit's own. */
const NO_PREFLIGHT_TYPES = new Set([
	'application/x-www-form-urlencoded',
	'multipart/form-data',
	'text/plain',
	'application/x-sveltekit-formdata',
	'text/ping', // <a ping>
	'' // none at all
]);

/**
 * Whether to refuse the request as a cross-site form post.
 *
 * @param url the request's address as the server sees it (`event.url`); its origin is the site's own
 * @param issuerOrigin the origin of the pacod-id issuer this server signs in at
 */
export function isCrossSiteForm(request: Request, url: URL, issuerOrigin: string): boolean {
	if (!CHANGING_METHODS.has(request.method)) return false;
	const type = request.headers.get('content-type')?.split(';', 1)[0].trim().toLowerCase() ?? '';
	if (!NO_PREFLIGHT_TYPES.has(type)) return false;
	const origin = request.headers.get('origin');
	if (origin === url.origin) return false;
	return !(origin === issuerOrigin && url.pathname === BACKCHANNEL_LOGOUT_PATH);
}
