import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { BACKCHANNEL_LOGOUT_PATH, isCrossSiteForm } from './csrf';

const SITE = 'https://www.example.org';
const ISSUER = 'https://id.example.org';
const FORM = 'application/x-www-form-urlencoded';

function refused({
	method = 'POST',
	type = FORM as string | null,
	origin = null as string | null,
	path = '/profile'
} = {}): boolean {
	const headers = new Headers();
	if (type !== null) headers.set('content-type', type);
	if (origin !== null) headers.set('origin', origin);
	const url = new URL(path, SITE);
	return isCrossSiteForm(new Request(url, { method, headers }), url, ISSUER);
}

describe('cross-site form posts', () => {
	it.each([
		FORM,
		'multipart/form-data; boundary=x',
		'text/plain;charset=UTF-8',
		'Text/Plain',
		'application/x-sveltekit-formdata',
		'text/ping',
		null
	])('are refused with the content type %s', (type) => {
		expect(refused({ type, origin: 'https://evil.example' })).toBe(true);
		expect(refused({ type, origin: SITE })).toBe(false);
	});

	it.each(['POST', 'PUT', 'PATCH', 'DELETE'])('are refused as %s', (method) => {
		expect(refused({ method, origin: 'https://evil.example' })).toBe(true);
	});

	it('are refused without an Origin, and with an opaque one', () => {
		expect(refused()).toBe(true);
		expect(refused({ origin: 'null' })).toBe(true);
	});

	it('take the whole origin into account: scheme, host and port', () => {
		expect(refused({ origin: 'http://www.example.org' })).toBe(true);
		expect(refused({ origin: `${SITE}:8443` })).toBe(true);
		expect(refused({ origin: `${SITE}.evil.example` })).toBe(true);
	});

	it('leave reads, and types that need a preflight, to the browser', () => {
		expect(refused({ method: 'GET', origin: 'https://evil.example' })).toBe(false);
		expect(refused({ type: 'application/json', origin: 'https://evil.example' })).toBe(false);
	});
});

describe("pacod-id's back-channel logout", () => {
	it('gets through with the issuer of the running server as its Origin', () => {
		expect(refused({ origin: ISSUER, path: BACKCHANNEL_LOGOUT_PATH })).toBe(false);
	});

	it('is the only path where the issuer is trusted', () => {
		expect(refused({ origin: ISSUER, path: '/auth/logout' })).toBe(true);
		expect(refused({ origin: ISSUER, path: `${BACKCHANNEL_LOGOUT_PATH}/x` })).toBe(true);
	});

	it('is refused from anywhere else', () => {
		expect(refused({ origin: 'https://evil.example', path: BACKCHANNEL_LOGOUT_PATH })).toBe(true);
		expect(refused({ path: BACKCHANNEL_LOGOUT_PATH })).toBe(true);
	});
});

// vite.config.ts switches SvelteKit's own check off, so the hook must be there, and first.
it('the check is the first hook after the request logger', () => {
	const hooks = readFileSync(new URL('../../hooks.server.ts', import.meta.url), 'utf8');
	expect(hooks).toMatch(/sequence\(\s*handleRequestLogger,\s*handleCsrf,/);
});
