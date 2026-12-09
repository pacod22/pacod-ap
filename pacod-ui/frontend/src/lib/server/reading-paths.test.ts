import { describe, expect, it } from 'vitest';
import { isReadingAppPath, wantsCamera } from './reading-paths';

describe('reading app paths', () => {
	it('guards a reading, the archive and the account page', () => {
		for (const p of ['/read/leaf', '/readings', '/readings/abc', '/me', '/me/']) {
			expect(isReadingAppPath(p), p).toBe(true);
		}
	});

	it('leaves the door, shared readings and lookalikes open', () => {
		for (const p of ['/read', '/r/slug', '/reading-admin', '/readingsx', '/media', '/']) {
			expect(isReadingAppPath(p), p).toBe(false);
		}
	});

	it('grants the camera only where photos are taken', () => {
		expect(wantsCamera('/read/leaf')).toBe(true);
		expect(wantsCamera('/read')).toBe(false);
		expect(wantsCamera('/chat')).toBe(false);
	});
});
