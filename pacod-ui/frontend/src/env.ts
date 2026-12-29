/**
 * Every environment variable the app reads. SvelteKit passes on only what is declared
 * here: a variable that is missing from this list is `undefined` in the app, whatever the
 * container has set (env.test.ts compares the list with the code).
 *
 * All are read when the server starts, never at build time, and all are optional here:
 * the image is built without them, and the module that needs a value checks it (the
 * sign-in's in lib/server/identity.ts, which stops the server with a message).
 */
import { defineEnvVars } from '@sveltejs/kit/env';
import { SITE_ENV_KEYS } from './lib/server/site-env';

const optional = { schema: (value: string | undefined) => value };

export const variables = defineEnvVars({
	// The site's identity, integrations and SEO (lib/server/site-config.ts).
	...Object.fromEntries(SITE_ENV_KEYS.map((key) => [key, optional])),
	SITE_ID: optional,
	SITES_DIR: optional,
	ENABLED_LOCALES: optional,

	// The sign-in (lib/server/identity.ts) and its sessions (lib/server/session.ts).
	ID_ISSUER: optional,
	ID_INTERNAL_URL: optional,
	ID_CLIENT_ID: optional,
	ID_CLIENT_SECRET: optional,
	SESSION_SECRET: optional,
	REDIS_URL: optional,

	// The backends, and what is reported to them.
	API_INTERNAL_URL: optional,
	ADMIN_API_INTERNAL_URL: optional,
	ANALYTICS_TRACKING_ENABLED: optional,
	CRAWLER_TRACKING_ENABLED: optional,
	CRAWLER_VERIFY_ENABLED: optional,
	CRAWLER_INGEST_TOKEN: optional,

	// Sent to the browser.
	PUBLIC_DEFAULT_PROFILE_ID: { ...optional, public: true }
});
