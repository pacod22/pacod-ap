/**
 * Origins allowed to make cross-site form posts: pacod-id's, for its back-channel
 * logout (a server-to-server `POST /auth/backchannel-logout` that carries the
 * issuer as its Origin; `@pacod/id-sveltekit` documents this).
 *
 * vite.config.ts reads them at BUILD time — SvelteKit bakes the list into the server
 * and checks it before any hook runs. One image serves every site of a deployment, and
 * each site may sign in at its own pacod-id realm (its own issuer), so the list is
 * `ID_ISSUERS` (comma-separated) together with `ID_ISSUER`, the variable the server
 * reads at run time (the Dockerfile takes both as build args). The server warns at
 * startup when the issuer it runs with is not in this list (lib/server/identity.ts).
 */
export function trustedOriginsFor(issuers: string[]): string[] {
	const origins = issuers
		.flatMap((value) => value.split(','))
		.map((issuer) => issuer.trim())
		.filter(Boolean)
		.map((issuer) => {
			try {
				return new URL(issuer).origin;
			} catch {
				throw new Error(`ID_ISSUERS / ID_ISSUER: not a URL: ${issuer}`);
			}
		});
	return [...new Set(origins)];
}
