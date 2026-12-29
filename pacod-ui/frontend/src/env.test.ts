import { readdirSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { variables } from './env';

const SRC = fileURLToPath(new URL('.', import.meta.url));

/** The names a module reads from lib/server/env.ts: `env.NAME`, and identity.ts's `required('NAME')`. */
function namesRead(source: string): string[] {
	if (!source.includes("import { env } from '#lib/server/env.ts'")) return [];
	return [...source.matchAll(/\benv\.([A-Z][A-Z0-9_]*)|\brequired\('([A-Z0-9_]+)'\)/g)].map(
		(match) => match[1] ?? match[2]
	);
}

describe('the declared environment variables', () => {
	it('include every one the server reads: SvelteKit hides the others without an error', () => {
		const read = new Set(
			readdirSync(SRC, { recursive: true, encoding: 'utf-8' })
				.filter((file) => /\.(ts|svelte)$/.test(file) && !file.endsWith('.test.ts'))
				.flatMap((file) => namesRead(readFileSync(`${SRC}${file}`, 'utf-8')))
		);
		expect([...read]).toEqual(expect.arrayContaining(['ID_ISSUER', 'SITE_URL', 'REDIS_URL']));
		expect([...read].filter((name) => !(name in variables))).toEqual([]);
	});

	it('send only the default profile to the browser', () => {
		const open = Object.entries(variables).filter(
			([, config]) => 'public' in config && config.public
		);
		expect(open.map(([name]) => name)).toEqual(['PUBLIC_DEFAULT_PROFILE_ID']);
	});
});
