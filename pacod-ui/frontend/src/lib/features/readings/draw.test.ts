import { afterEach, describe, expect, it, vi } from 'vitest';
import { drawnThings, frameOf, moveInDeck, randomInt, shuffle } from './draw';
import type { LayoutSpec } from './index';

const deck78 = Array.from({ length: 78 }, (_, i) => `e${i}`);
const row: LayoutSpec = {
	aspect: 1.5,
	positions: [
		{ id: 'left', label: {}, x: 0.05, y: 0.3, w: 0.25, h: 0.4 },
		{ id: 'middle', label: {}, x: 0.375, y: 0.3, w: 0.25, h: 0.4 },
		{ id: 'right', label: {}, x: 0.7, y: 0.3, w: 0.25, h: 0.4 }
	]
};

afterEach(() => vi.restoreAllMocks());

describe('randomInt', () => {
	it('stays below its bound', () => {
		for (let i = 0; i < 500; i++) expect(randomInt(3)).toBeLessThan(3);
	});

	it('draws again instead of favouring the small numbers', () => {
		// 2^32 is 4 * 1073741824; with 3 the last number has no whole group of its own.
		const raw = [2 ** 32 - 1, 7];
		const get = vi.spyOn(crypto, 'getRandomValues').mockImplementation((a) => {
			(a as Uint32Array)[0] = raw.shift()!;
			return a;
		});
		expect(randomInt(3)).toBe(1);
		expect(get).toHaveBeenCalledTimes(2);
	});
});

describe('shuffle', () => {
	it('has every entry once and leaves the list alone', () => {
		const before = [...deck78];
		const faces = shuffle(deck78, 0.33);
		expect(faces.map((f) => f.entry).sort()).toEqual([...deck78].sort());
		expect(deck78).toEqual(before);
	});

	it('brings every entry to every place about equally often', () => {
		const rounds = 6000;
		const at = [0, 0, 0, 0, 0, 0].map(() => [0, 0, 0, 0, 0, 0]);
		const six = ['0', '1', '2', '3', '4', '5'];
		for (let i = 0; i < rounds; i++)
			shuffle(six, 0).forEach((f, place) => at[Number(f.entry)][place]++);
		// 1000 each; the standard deviation is 29, so 6 of them never happen by chance.
		for (const counts of at) for (const n of counts) expect(Math.abs(n - 1000)).toBeLessThan(175);
	});

	it.each([
		[0, 0, 0],
		[1, 1, 1],
		[0.33, 0.3, 0.36]
	])('turns the share %d of them upside down', (share, low, high) => {
		let turned = 0;
		for (let i = 0; i < 200; i++) turned += shuffle(deck78, share).filter((f) => f.reversed).length;
		const part = turned / (200 * 78);
		expect(part).toBeGreaterThanOrEqual(low);
		expect(part).toBeLessThanOrEqual(high);
	});
});

describe('drawnThings', () => {
	const deck = [
		{ entry: 'ring', reversed: false },
		{ entry: 'egg', reversed: true },
		{ entry: 'wedge', reversed: false },
		{ entry: 'cube', reversed: false }
	];

	it('puts what was taken, as it lay, at the places in their order', () => {
		expect(drawnThings(row, deck, [3, 1, 0])).toEqual([
			{ position: 'left', entry: 'cube', reversed: false },
			{ position: 'middle', entry: 'egg', reversed: true },
			{ position: 'right', entry: 'ring', reversed: false }
		]);
	});

	it('has no more of them than there are places', () => {
		expect(drawnThings(row, deck, [0, 1, 2, 3])).toHaveLength(3);
	});
});

describe('frameOf', () => {
	// The same numbers as in pacod-api's test_reading_drawn.py: the server marks the picture
	// this module draws.
	it('is as high as its place for something narrow', () => {
		const f = frameOf(row.positions[0], row, 0.5);
		expect(f.w).toBeCloseTo((0.4 * 0.5) / 1.5);
		expect(f.x).toBeCloseTo(0.05 + (0.25 - (0.4 * 0.5) / 1.5) / 2);
		expect([f.y, f.h]).toEqual([0.3, 0.4]);
	});

	it('is as wide as its place for something broad', () => {
		const f = frameOf(row.positions[0], row, 1.25);
		expect(f.x).toBeCloseTo(0.05);
		expect(f.y).toBeCloseTo(0.35);
		expect(f.w).toBeCloseTo(0.25);
		expect(f.h).toBeCloseTo(0.3);
	});
});

describe('moveInDeck', () => {
	it.each([
		['ArrowRight', 5, 6],
		['ArrowLeft', 5, 4],
		['ArrowDown', 5, 18],
		['ArrowUp', 18, 5],
		['Home', 40, 0],
		['End', 40, 77]
	])('%s goes from %i to %i', (key, from, to) => {
		expect(moveInDeck(key, from, 78, 13)).toBe(to);
	});

	it('stays at the edges and leaves other keys alone', () => {
		expect(moveInDeck('ArrowLeft', 0, 78, 13)).toBe(0);
		expect(moveInDeck('ArrowDown', 70, 78, 13)).toBe(70);
		expect(moveInDeck('Enter', 5, 78, 13)).toBeNull();
	});
});
