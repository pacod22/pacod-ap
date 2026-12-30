import { describe, expect, it } from 'vitest';
import { assess, MIN_SIDE_PX, type Pixels } from './quality';

const W = 960;
const H = 720;

/** A cloth of one brightness with five patterned things on it, as a photo would show them. */
function photo({
	cloth = 40,
	low = 60,
	high = 190,
	soft = 0,
	light = 1,
	glare = null as null | { x: number; y: number; r: number; fade: number }
} = {}): Pixels {
	const grey = new Float32Array(W * H).fill(cloth);
	const things = [
		[80, 260],
		[400, 260],
		[720, 260],
		[400, 20],
		[400, 500]
	];
	for (const [x0, y0] of things) {
		for (let y = y0; y < y0 + 200; y++) {
			for (let x = x0; x < x0 + 140; x++) {
				// Uneven stripes and blocks: edges in both directions, as a drawing has.
				const on = (x * 7 + ((y / 11) | 0) * 13) % 29 < 13;
				grey[y * W + x] = on ? high : low;
			}
		}
	}
	let px: Float32Array = grey;
	for (let pass = 0; pass < soft; pass++) px = blur(px);
	const data = new Uint8ClampedArray(W * H * 4);
	for (let y = 0; y < H; y++) {
		for (let x = 0; x < W; x++) {
			let v = px[y * W + x] * light;
			if (glare) {
				const d = Math.hypot(x - glare.x, y - glare.y);
				const cover = Math.min(1, Math.max(0, (glare.r + glare.fade - d) / (glare.fade || 1)));
				v = v * (1 - cover) + 250 * cover;
			}
			const p = (y * W + x) * 4;
			data[p] = data[p + 1] = data[p + 2] = v;
			data[p + 3] = 255;
		}
	}
	return { data, width: W, height: H };
}

function blur(src: Float32Array): Float32Array {
	const r = 6;
	const pass = (from: Float32Array, step: number, along: number, across: number, jump: number) => {
		const to = new Float32Array(from.length);
		for (let line = 0; line < across; line++) {
			for (let i = 0; i < along; i++) {
				let sum = 0;
				let n = 0;
				for (let k = Math.max(0, i - r); k <= Math.min(along - 1, i + r); k++) {
					sum += from[line * jump + k * step];
					n++;
				}
				to[line * jump + i * step] = sum / n;
			}
		}
		return to;
	};
	return pass(pass(src, 1, W, H, W), W, H, W, 1);
}

describe('assess', () => {
	it('accepts a sharp photo on a dark, a middling and a white cloth', () => {
		for (const cloth of [8, 110, 252]) {
			expect(assess(photo({ cloth })).reason, `cloth ${cloth}`).toBeNull();
		}
	});

	it('finds a photo out of focus, whatever lies on the table', () => {
		expect(assess(photo({ soft: 2 })).reason).toBe('blurred');
		expect(assess(photo({ soft: 2, cloth: 252 })).reason).toBe('blurred');
	});

	it('finds one taken in the dark, but not a dim one', () => {
		expect(assess(photo({ light: 0.15 })).reason).toBe('dark');
		expect(assess(photo({ light: 0.5 })).reason).toBeNull();
	});

	it('finds one that is washed out', () => {
		expect(assess(photo({ cloth: 200, light: 5 })).reason).toBe('bright');
	});

	it('finds glare over one of the things, with a hard edge and a soft one', () => {
		for (const fade of [0, 60]) {
			const report = assess(photo({ glare: { x: 790, y: 360, r: 110, fade } }));
			expect(report.reason, `fade ${fade}`).toBe('bright');
		}
	});

	it('does not mind a small highlight', () => {
		expect(assess(photo({ glare: { x: 790, y: 360, r: 30, fade: 10 } })).reason).toBeNull();
	});

	it('judges the size by the photo itself, not by the copy it is measured on', () => {
		const px = photo();
		expect(assess(px, { width: 4000, height: MIN_SIDE_PX - 1 }).reason).toBe('small');
		expect(assess(px, { width: 4000, height: 3000 }).reason).toBeNull();
	});

	it('survives an empty table and a picture smaller than a tile', () => {
		const flat = { data: new Uint8ClampedArray(64 * 64 * 4).fill(120), width: 64, height: 64 };
		expect(assess(flat, { width: 2000, height: 2000 }).reason).toBe('blurred');
		const tiny = { data: new Uint8ClampedArray(8 * 8 * 4).fill(120), width: 8, height: 8 };
		expect(assess(tiny).reason).toBe('small');
	});
});
