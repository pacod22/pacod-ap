import { describe, expect, it } from 'vitest';
import { SIGN_IN_PATH, signInHref, withLanding } from './auth-links';

function params(href: string): URLSearchParams {
	const u = new URL(href, 'http://app.invalid');
	expect(u.pathname).toBe(SIGN_IN_PATH);
	return u.searchParams;
}

describe('signInHref', () => {
	it('leaves the destination to the site when none is given', () => {
		expect(params(signInHref()).has('next')).toBe(false);
		expect(params(signInHref(null)).has('next')).toBe(false);
		expect(params(signInHref('')).has('next')).toBe(false);
		expect(params(signInHref(undefined, { locale: 'bg' })).get('ui_locales')).toBe('bg');
	});

	it('carries the destination with its query string', () => {
		expect(params(signInHref('/chat?agent=tax&x=1')).get('next')).toBe('/chat?agent=tax&x=1');
	});

	it('asks for sign-up with prompt=create', () => {
		expect(params(signInHref('/chat', { create: true })).get('prompt')).toBe('create');
		expect(params(signInHref('/chat')).has('prompt')).toBe(false);
	});

	it('asks for the password again after a refused session (prompt=login)', () => {
		expect(params(signInHref('/chat', { reauth: true })).get('prompt')).toBe('login');
		expect(params(signInHref('/chat', { reauth: true, create: true })).get('prompt')).toBe(
			'create'
		);
	});

	it('passes the UI language as ui_locales', () => {
		expect(params(signInHref('/chat', { locale: 'bg' })).get('ui_locales')).toBe('bg');
		expect(params(signInHref('/chat')).has('ui_locales')).toBe(false);
	});
});

describe('withLanding', () => {
	const at = (path: string) => new URL(path, 'https://app.example');

	it("sends a sign-in without a destination to the site's landing", () => {
		expect(withLanding(at('/auth/login'), 'GET', '/chat')?.searchParams.get('next')).toBe('/chat');
		expect(withLanding(at('/auth/login?next='), 'GET', '/read')?.searchParams.get('next')).toBe(
			'/read'
		);
	});

	it('keeps the rest of the query', () => {
		const to = withLanding(at('/auth/login?prompt=create&ui_locales=de'), 'GET', '/chat');
		expect(to?.searchParams.get('prompt')).toBe('create');
		expect(to?.searchParams.get('ui_locales')).toBe('de');
	});

	it('leaves alone a sign-in with a destination, and every other request', () => {
		expect(withLanding(at('/auth/login?next=/app'), 'GET', '/chat')).toBeNull();
		expect(withLanding(at('/auth/callback'), 'GET', '/chat')).toBeNull();
		expect(withLanding(at('/auth/login'), 'POST', '/chat')).toBeNull();
		expect(withLanding(at('/chat'), 'GET', '/chat')).toBeNull();
	});
});
