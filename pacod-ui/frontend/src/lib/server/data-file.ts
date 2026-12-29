/**
 * Reading a deployment's JSON data files (`SITES_DIR`): parsed, validated and cached
 * until the file changes (mtime and size).
 *
 * `readStrict` is for server start: an invalid file throws `SiteDataError` naming it.
 * `read` is for requests: a file that turned invalid (or vanished, when required)
 * after it was last good keeps serving its last good value, with one error in the
 * log per change.
 *
 * A leaf: it imports nothing of the app's but the logger, so `site.ts`, `site-data.ts`
 * and `site-config.ts` can all build on it without importing one another in a cycle.
 */
import { readFileSync, statSync } from 'node:fs';
import type { ZodError } from 'zod';
import { logger } from './logger';

export class SiteDataError extends Error {
	override name = 'SiteDataError';
}

/** The first problems of a file, each with where it is, for a SiteDataError. */
export function zodProblems(err: ZodError): string {
	return err.issues
		.slice(0, 5)
		.map((i) => {
			// A bad record key is reported as "Invalid key in record"; why is one level down.
			const message = (i.code === 'invalid_key' && i.issues[0]?.message) || i.message;
			return `${i.path.join('.') || '(top)'}: ${message}`;
		})
		.join('; ');
}

interface Entry {
	mtimeMs: number;
	size: number;
	value: unknown;
	/** The mtime an error was last logged for, so a bad file logs once. */
	loggedBadMtime?: number;
}
const cache = new Map<string, Entry>();

export function isMissing(err: unknown): boolean {
	return (err as NodeJS.ErrnoException)?.code === 'ENOENT';
}

/** The parsed file, or null when it does not exist. Throws SiteDataError when invalid. */
export function readStrict<T>(file: string, parse: (raw: unknown, file: string) => T): T | null {
	let st;
	try {
		st = statSync(file);
	} catch (err) {
		if (isMissing(err)) return null;
		throw new SiteDataError(`${file}: ${(err as Error).message}`);
	}
	const hit = cache.get(file);
	if (hit && hit.mtimeMs === st.mtimeMs && hit.size === st.size) return hit.value as T;
	let raw: unknown;
	try {
		raw = JSON.parse(readFileSync(file, 'utf-8'));
	} catch (err) {
		throw new SiteDataError(`${file}: not valid JSON (${(err as Error).message})`);
	}
	const value = parse(raw, file);
	cache.set(file, { mtimeMs: st.mtimeMs, size: st.size, value });
	return value;
}

/**
 * Request-time read: a file that turned invalid (or vanished, when `required`)
 * since it was last good keeps its last good value, logged once per change.
 */
export function read<T>(
	file: string,
	parse: (raw: unknown, file: string) => T,
	required: boolean
): T | null {
	try {
		const value = readStrict(file, parse);
		if (value === null && required) throw new SiteDataError(`${file}: missing`);
		if (value === null) cache.delete(file);
		return value;
	} catch (err) {
		const last = cache.get(file);
		if (!last) throw err;
		let mtime = -1;
		try {
			mtime = statSync(file).mtimeMs;
		} catch {
			/* gone */
		}
		if (last.loggedBadMtime !== mtime) {
			last.loggedBadMtime = mtime;
			logger.error('site_data.invalid_kept_last_good', { file, error: String(err) });
		}
		return last.value as T;
	}
}
