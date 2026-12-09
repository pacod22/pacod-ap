import { beforeEach, describe, expect, it } from 'vitest';
import { appOffered, resetAppOffer } from './app-offer';

const BUILD = {
	id: 1,
	version_name: '1.0',
	version_code: 1,
	bytes: 10,
	sha256: 'a'.repeat(64)
};

function api(...answers: (Record<string, unknown> | number | Error)[]) {
	const calls: string[] = [];
	const fetcher = async (path: string) => {
		calls.push(path);
		const a = answers.shift();
		if (a instanceof Error) throw a;
		if (typeof a === 'number') return new Response('{}', { status: a });
		return new Response(JSON.stringify(a), { status: 200 });
	};
	return { fetcher, calls };
}

beforeEach(() => resetAppOffer());

describe('appOffered', () => {
	it('is a current build or a store link', async () => {
		const none = { apk_enabled: true, play_store_url: '', app_store_url: '', current: null };
		expect(await appOffered(api(none).fetcher, 0)).toBe(false);
		resetAppOffer();
		expect(await appOffered(api({ ...none, current: BUILD }).fetcher, 0)).toBe(true);
		resetAppOffer();
		const play = { ...none, apk_enabled: false, play_store_url: 'https://play.google.com/x' };
		expect(await appOffered(api(play).fetcher, 0)).toBe(true);
	});

	it('asks the API at most once a minute, and keeps the last answer when it fails', async () => {
		const offer = { apk_enabled: true, play_store_url: '', app_store_url: '', current: BUILD };
		const { fetcher, calls } = api(offer, 503, new Error('down'));
		expect(await appOffered(fetcher, 0)).toBe(true);
		expect(await appOffered(fetcher, 59_000)).toBe(true);
		expect(calls).toHaveLength(1);
		expect(await appOffered(fetcher, 61_000)).toBe(true); // 503: the last answer stands
		expect(await appOffered(fetcher, 62_000)).toBe(true); // thrown: same
		expect(calls).toEqual(Array(3).fill('/api/v1/public/app-releases/current'));
	});

	it('is "no" when the API never answered', async () => {
		expect(await appOffered(api(new Error('down')).fetcher, 0)).toBe(false);
	});
});
