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

	it.each([
		['Prompt not found', 'Prompt not found'],
		[{ code: 'invalid_prompt', message: 'A placeholder is missing' }, 'A placeholder is missing'],
		[[{ msg: 'Field required' }, { msg: 'Too long' }], 'Field required; Too long'],
		[{ code: 'no_message' }, 'Unprocessable Entity']
	])('a refusal says why, however the backend words it: %j', async (detail, message) => {
		vi.spyOn(console, 'warn').mockImplementation(() => {});
		vi.stubGlobal('fetch', () =>
			Promise.resolve(
				Response.json({ detail }, { status: 422, statusText: 'Unprocessable Entity' })
			)
		);
		await expect(new ApiClient().get('/v1/x')).rejects.toMatchObject({
			status: 422,
			message,
			body: { detail }
		});
	});
});
