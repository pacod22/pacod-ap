/**
 * Is this photo good enough to send? Asked in the browser, before anything is uploaded:
 * a photo that reaches the agent is paid for, whether it can be read or not.
 *
 * The server scores every photo as well (pacod-api app/readings/images.py), over the whole
 * frame. That says little about things lying on a table: on a dark cloth the frame is dark
 * and on a white one it is bright, however well the things themselves are lit. So the frame
 * is cut into tiles here, and only the tiles with the most detail are judged: that is where
 * something lies.
 *
 * A heuristic, and only advice: the person can always send the photo anyway.
 */

export type QualityReason = 'blurred' | 'dark' | 'bright' | 'small';

export interface QualityReport {
	/** null: good enough. */
	reason: QualityReason | null;
	/** How steep the edges are where the detail is, 0..1: the share of a tile's whole range of
	 *  brightness that one step from pixel to pixel covers. Low when out of focus. */
	sharpness: number;
	/** Mean brightness (0..255) of the tiles with detail. */
	light: number;
	/** The burnt-out area against that and the detail together, 0..1: one thing on the table
	 *  hidden under a reflection. 0 on a white cloth. */
	glare: number;
}

/** What `ImageData` has of a picture; a plain object in the tests. */
export interface Pixels {
	data: Uint8ClampedArray | Uint8Array;
	width: number;
	height: number;
}

/** The longest edge photos are measured at: sharpness depends on the resolution. */
export const MEASURE_PX = 1024;
/** The shorter side a photo needs, in its own pixels. */
export const MIN_SIDE_PX = 480;

const TILE = 32;
/** The share of tiles that counts as "where the detail is". */
const DETAIL_SHARE = 0.15;
/** A burnt-out area this large is the cloth, not glare. */
const CLOTH_SHARE = 1 / 3;
/** From here on a pixel counts as burnt out. */
const WHITE = 240;
/** Measured on composed photos: sharp ones score 0.5 to 0.7 in sharpness and a small webcam
 *  picture that could still be read 0.27; one too blurred to read stays below 0.15. */
const LIMITS = {
	sharpness: 0.18,
	light: 32,
	burnt: 0.6,
	glare: 0.1
};

export function assess(px: Pixels, original?: { width: number; height: number }): QualityReport {
	const { width: w, height: h, data } = px;
	const luma = new Float32Array(w * h);
	for (let i = 0, p = 0; i < luma.length; i++, p += 4) {
		luma[i] = 0.299 * data[p] + 0.587 * data[p + 1] + 0.114 * data[p + 2];
	}

	const cols = Math.max(1, Math.floor(w / TILE));
	const rows = Math.max(1, Math.floor(h / TILE));
	const tiles: Tile[] = [];
	for (let r = 0; r < rows; r++) {
		for (let c = 0; c < cols; c++) tiles.push(measure(luma, w, h, c * TILE, r * TILE));
	}

	// By contrast, not by edges: a blurred photo has no edges anywhere, but what lies on the
	// table still stands out from it.
	const byDetail = [...tiles].sort((a, b) => b.contrast - a.contrast);
	const detail = byDetail.slice(0, Math.max(4, Math.round(tiles.length * DETAIL_SHARE)));
	const mean = (of: (t: Tile) => number) => detail.reduce((s, t) => s + of(t), 0) / detail.length;
	const sharpness = mean((t) => t.steepness);
	const light = mean((t) => t.light);
	const burnt = tiles.filter((t) => t.white > 0.9).length;
	const glare = burnt < tiles.length * CLOTH_SHARE ? burnt / (burnt + detail.length) : 0;

	const size = original ?? { width: w, height: h };
	let reason: QualityReason | null = null;
	if (Math.min(size.width, size.height) < MIN_SIDE_PX) reason = 'small';
	else if (light < LIMITS.light) reason = 'dark';
	else if (mean((t) => t.white) > LIMITS.burnt || glare > LIMITS.glare) reason = 'bright';
	else if (sharpness < LIMITS.sharpness) reason = 'blurred';
	return { reason, sharpness, light, glare };
}

interface Tile {
	/** Standard deviation of the brightness. */
	contrast: number;
	/** Its steepest edge against its range of brightness; 0 for a tile without any. */
	steepness: number;
	light: number;
	/** The share of its pixels that are burnt out. */
	white: number;
}

function measure(luma: Float32Array, w: number, h: number, x0: number, y0: number): Tile {
	const x1 = Math.min(x0 + TILE, w);
	const y1 = Math.min(y0 + TILE, h);
	let n = 0;
	let sum = 0;
	let squares = 0;
	let white = 0;
	let low = 255;
	let high = 0;
	// The steepest steps of the tile. The tenth is taken, not the first: single bright pixels
	// are noise.
	const steps = new Float32Array(10);
	for (let y = y0; y < y1; y++) {
		for (let x = x0; x < x1; x++) {
			const v = luma[y * w + x];
			n++;
			sum += v;
			squares += v * v;
			if (v >= WHITE) white++;
			if (v < low) low = v;
			if (v > high) high = v;
			const right = x + 1 < w ? luma[y * w + x + 1] : v;
			const below = y + 1 < h ? luma[(y + 1) * w + x] : v;
			let step = Math.max(Math.abs(right - v), Math.abs(below - v));
			for (let k = 0; k < steps.length && step > steps[steps.length - 1]; k++) {
				if (step > steps[k]) [steps[k], step] = [step, steps[k]];
			}
		}
	}
	const light = sum / n;
	return {
		light,
		contrast: Math.sqrt(Math.max(0, squares / n - light * light)),
		steepness: high - low > 8 ? steps[steps.length - 1] / (high - low) : 0,
		white: white / n
	};
}

/** Decode a photo as the browser shows it (upright) and assess it. A photo that cannot be
 *  measured is not held back: the server refuses what is no picture. */
export async function assessPhoto(blob: Blob): Promise<QualityReport | null> {
	try {
		const bitmap = await createImageBitmap(blob, { imageOrientation: 'from-image' });
		try {
			const scale = Math.min(1, MEASURE_PX / Math.max(bitmap.width, bitmap.height));
			const w = Math.max(1, Math.round(bitmap.width * scale));
			const h = Math.max(1, Math.round(bitmap.height * scale));
			const canvas = document.createElement('canvas');
			canvas.width = w;
			canvas.height = h;
			const ctx = canvas.getContext('2d', { willReadFrequently: true });
			if (!ctx) return null;
			ctx.imageSmoothingQuality = 'high';
			ctx.drawImage(bitmap, 0, 0, w, h);
			return assess(ctx.getImageData(0, 0, w, h), { width: bitmap.width, height: bitmap.height });
		} finally {
			bitmap.close();
		}
	} catch {
		return null;
	}
}
