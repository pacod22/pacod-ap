import { describe, expect, it } from 'vitest';
import { trustedOriginsFor } from '../../../svelte.config.js';

describe('the CSRF trusted origins (build time)', () => {
	it('take every issuer of ID_ISSUERS and ID_ISSUER, as origins, once each', () => {
		expect(
			trustedOriginsFor([
				'https://id.example.org/, https://id.example.net/realm',
				'https://id.example.org'
			])
		).toEqual(['https://id.example.org', 'https://id.example.net']);
	});

	it('are empty without either, and refuse a value that is not a URL', () => {
		expect(trustedOriginsFor(['', ''])).toEqual([]);
		expect(() => trustedOriginsFor(['id.example.org'])).toThrow(/not a URL/);
	});
});
