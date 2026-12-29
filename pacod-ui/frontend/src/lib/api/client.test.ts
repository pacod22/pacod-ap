import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiClient } from './client';

afterEach(() => vi.unstubAllGlobals());

describe('ApiClient', () => {
	it('calls fetch as the browser requires: not as a method of another object', async () => {
		vi.stubGlobal('fetch', function (this: unknown, url: string) {
			if (this !== undefined && this !== globalThis) throw new TypeError('Illegal invocation');
			return Promise.resolve(Response.json({ url }));
		});
		await expect(new ApiClient().get('/v1/quota')).resolves.toEqual({ url: '/api/v1/quota' });
	});
});
