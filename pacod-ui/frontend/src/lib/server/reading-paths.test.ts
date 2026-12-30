import { describe, expect, it } from 'vitest';
import { isReadingAppPath, wantsCamera } from './reading-paths';

describe('reading app paths', () => {
	it('guards a reading, the archive, the library and the account page', () => {
		for (const p of [
			'/read/leaf',
			'/readings',
			'/readings/abc',
			'/library/stones',
			'/library/stones/flat-1',
			'/me',
			'/me/'
		]) {
			expect(isReadingAppPath(p), p).toBe(true);
		}
	});

	it('leaves the door, shared readings and lookalikes open', () => {
		for (const p of [
			'/read',
			'/r/slug',
			'/reading-admin',
			'/readingsx',
			'/library',
			'/media',
			'/'
		]) {
			expect(isReadingAppPath(p), p).toBe(false);
		}
	});

	it('grants the camera only where photos are taken', () => {
		expect(wantsCamera('/read/leaf')).toBe(true);
		expect(wantsCamera('/library/stones')).toBe(false);
		expect(wantsCamera('/read')).toBe(false);
		expect(wantsCamera('/chat')).toBe(false);
	});
});
