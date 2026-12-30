import { afterEach, describe, expect, it, vi } from 'vitest';
import {
	imagesFrom,
	looksLikeImage,
	MAX_BYTES,
	MAX_EDGE_PX,
	plan,
	prepareUpload,
	UploadError
} from './upload';

const file = (name: string, type: string, size = 10) =>
	new File([new Uint8Array(size)], name, { type });

afterEach(() => vi.unstubAllGlobals());

/** A browser that decodes every file to a picture of this size (or none at all). */
function decoder(size: { width: number; height: number } | null) {
	const close = vi.fn();
	const decode = vi.fn(async () => {
		if (!size) throw new DOMException('cannot decode', 'InvalidStateError');
		return { ...size, close };
	});
	vi.stubGlobal('createImageBitmap', decode);
	return { decode, close };
}

/** A canvas that writes `out`, and what was drawn on it. */
function canvas(out: Blob | null) {
	const ctx = { fillRect: vi.fn(), drawImage: vi.fn(), fillStyle: '', imageSmoothingQuality: '' };
	const el = {
		width: 0,
		height: 0,
		getContext: () => ctx,
		toBlob: (done: (b: Blob | null) => void) => done(out)
	};
	vi.stubGlobal('document', { createElement: () => el });
	return { el, ctx };
}

describe('looksLikeImage', () => {
	it('goes by the type, and by the name where the system gives no type', () => {
		expect(looksLikeImage(file('a.jpg', 'image/jpeg'))).toBe(true);
		expect(looksLikeImage(file('IMG_1.HEIC', ''))).toBe(true);
		expect(looksLikeImage(file('notes.pdf', 'application/pdf'))).toBe(false);
		expect(looksLikeImage(file('photo.jpg', 'text/html'))).toBe(false);
		expect(looksLikeImage(file('notes', ''))).toBe(false);
	});
});

describe('imagesFrom', () => {
	it('takes the pictures out of a drop or a paste', () => {
		const files = [file('a.txt', 'text/plain'), file('b.png', 'image/png')];
		expect(imagesFrom({ files } as unknown as DataTransfer).map((f) => f.name)).toEqual(['b.png']);
		expect(imagesFrom(null)).toEqual([]);
	});
});

describe('plan', () => {
	it('sends an ordinary JPEG as it is', () => {
		expect(plan({ type: 'image/jpeg', size: 2_000_000 }, 3000, 2000)).toEqual({
			keep: true,
			width: 3000,
			height: 2000
		});
	});

	it('makes a large one smaller, in proportion', () => {
		expect(plan({ type: 'image/jpeg', size: 2_000_000 }, 6000, 8000)).toEqual({
			keep: false,
			width: 2250,
			height: MAX_EDGE_PX
		});
	});

	it('writes anew what is too heavy, and what is no JPEG', () => {
		expect(plan({ type: 'image/jpeg', size: MAX_BYTES + 1 }, 2000, 2000).keep).toBe(false);
		expect(plan({ type: 'image/png', size: 100 }, 2000, 2000).keep).toBe(false);
	});
});

describe('prepareUpload', () => {
	const problem = (f: File) =>
		prepareUpload(f).then(
			() => null,
			(e) => (e instanceof UploadError ? e.problem : e)
		);

	it('refuses what is no picture without opening it', async () => {
		const { decode } = decoder({ width: 100, height: 100 });
		expect(await problem(file('notes.pdf', 'application/pdf'))).toBe('not_image');
		expect(decode).not.toHaveBeenCalled();
	});

	it('says so when this browser cannot open the picture', async () => {
		decoder(null);
		expect(await problem(file('IMG_1.HEIC', 'image/heic'))).toBe('unsupported');
	});

	it('refuses a picture of a few pixels', async () => {
		const { close } = decoder({ width: 16, height: 400 });
		expect(await problem(file('dot.png', 'image/png'))).toBe('too_small');
		expect(close).toHaveBeenCalled();
	});

	it('hands an ordinary JPEG through untouched', async () => {
		decoder({ width: 1600, height: 1200 });
		const f = file('a.jpg', 'image/jpeg');
		expect(await prepareUpload(f)).toBe(f);
	});

	it('turns anything else into a JPEG on white, upright and no larger than needed', async () => {
		const { decode } = decoder({ width: 6000, height: 3000 });
		const out = new Blob(['jpeg'], { type: 'image/jpeg' });
		const { el, ctx } = canvas(out);
		expect(await prepareUpload(file('a.png', 'image/png'))).toBe(out);
		expect(decode).toHaveBeenCalledWith(expect.anything(), { imageOrientation: 'from-image' });
		expect([el.width, el.height]).toEqual([MAX_EDGE_PX, MAX_EDGE_PX / 2]);
		expect(ctx.fillStyle).toBe('#fff');
		expect(ctx.fillRect.mock.invocationCallOrder[0]).toBeLessThan(
			ctx.drawImage.mock.invocationCallOrder[0]
		);
	});
});
