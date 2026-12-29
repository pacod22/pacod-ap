/**
 * The server's environment variables as one object, `env.SITE_URL`: some are looked up by
 * name, and the tests replace the object. Only what src/env.ts declares is in it.
 */
import * as declared from '$app/env/private';

export const env: Readonly<Record<string, string | undefined>> = declared;
