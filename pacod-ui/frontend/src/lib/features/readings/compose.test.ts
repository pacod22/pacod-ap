import { afterEach, describe, expect, it, vi } from 'vitest';
import { composeDraw, type Placed } from './compose';

const colours = { ground: '#222', plain: '#fff', ink: '#111' };
const placed: Placed[] = [
	{ src: '/a.webp', name: 'A', reversed: false, frame: { x: 0, y: 0, w: 0.2, h: 0.5 } },
	{ src: '', name: 'Bare', reversed: true, frame: { x: 0.5, y: 0.5, w: 0.2, h: 0.5 } }
];

/** A browser whose pictures decode (or not), and a canvas that notes what is drawn on it. */
function browser(decodes = true, blob: Blob | null = new Blob(['x'], { type: 'image/jpeg' })) {
	const log: unknown[][] = [];
	const note =
		(name: string) =>
		(...args: unknown[]) =>
			void log.push([name, ...args]);
	const ctx = Object.fromEntries(
		['fillRect', 'save', 'restore', 'translate', 'rotate', 'drawImage', 'fillText'].map((n) => [
			n,
			note(n)
		])
	);
	const el = {
		width: 0,
		height: 0,
		getContext: () => ctx,
		toBlob: (done: (b: Blob | null) => void) => done(blob)
	};
	vi.stubGlobal('document', { createElement: () => el });
	vi.stubGlobal(
		'Image',
		class {
			src = '';
			decode = async () => {
				if (!decodes) throw new DOMException('gone', 'EncodingError');
			};
		}
	);
	return { el, log, blob };
}

afterEach(() => vi.unstubAllGlobals());

describe('composeDraw', () => {
	it('draws each thing in its frame, the reversed ones turned round', async () => {
		const { el, log, blob } = browser();
		expect(await composeDraw(placed, 1.5, colours)).toBe(blob);
		expect([el.width, el.height]).toEqual([1200, 800]);
		const names = log.map(([n]) => n);
		expect(names.filter((n) => n === 'drawImage')).toHaveLength(1);
		expect(log.filter(([n]) => n === 'translate')).toEqual([
			['translate', 120, 200],
			['translate', 720, 600]
		]);
		expect(log.filter(([n]) => n === 'rotate')).toEqual([['rotate', Math.PI]]);
		// One without a picture is there by its name.
		expect(log.find(([n]) => n === 'fillText')?.[1]).toBe('Bare');
	});

	it('keeps the longest edge for a tall frame', async () => {
		const { el } = browser();
		await composeDraw(placed, 0.5, colours);
		expect([el.width, el.height]).toEqual([600, 1200]);
	});

	it('fails when a picture is missing, rather than leaving a hole', async () => {
		browser(false);
		await expect(composeDraw(placed, 1, colours)).rejects.toThrow();
	});

	it('fails when the canvas gives nothing', async () => {
		browser(true, null);
		await expect(composeDraw(placed, 1, colours)).rejects.toThrow('no picture');
	});
});
