/**
 * Prepare a chosen, dropped or pasted file for a reading.
 *
 * The photo is decoded here, in the browser: a file that is no picture (or one this browser
 * cannot open, as Chrome cannot open an iPhone's HEIC) is turned down at once with a reason,
 * and a large one is made smaller, so the server's size limit is no obstacle. The server
 * decodes and strips every photo again (pacod-api app/readings/images.py).
 */

export type UploadProblem = 'not_image' | 'unsupported' | 'too_small';

export class UploadError extends Error {
	constructor(public problem: UploadProblem) {
		super(problem);
		this.name = 'UploadError';
	}
}

/** The longest edge a photo is sent with: more than the agent looks at. */
export const MAX_EDGE_PX = 3000;
/** A JPEG up to this size is sent as it is (the server's limit is 12 MB). */
export const MAX_BYTES = 8 * 1024 * 1024;
/** What the server refuses as no photo at all. */
export const MIN_EDGE_PX = 32;

/** What the file dialog offers. HEIC is named: Safari opens it, and where the browser cannot,
 *  the person is told so instead of not finding the photo. */
export const ACCEPT = 'image/*,.heic,.heif';

const IMAGE_NAME = /\.(jpe?g|png|webp|gif|bmp|avif|heic|heif|tiff?)$/i;

/** Whether a file claims to be a picture. Some systems give HEIC files no type at all. */
export function looksLikeImage(file: { type: string; name?: string }): boolean {
	return file.type.startsWith('image/') || (!file.type && IMAGE_NAME.test(file.name ?? ''));
}

/** The pictures of a drop or a paste, in order. */
export function imagesFrom(data: DataTransfer | null): File[] {
	return [...(data?.files ?? [])].filter(looksLikeImage);
}

/** What to do with a decoded picture: keep the file's own bytes, or write a new JPEG. */
export function plan(
	file: { type: string; size: number },
	width: number,
	height: number
): { keep: boolean; width: number; height: number } {
	const scale = Math.min(1, MAX_EDGE_PX / Math.max(width, height));
	return {
		keep: file.type === 'image/jpeg' && scale === 1 && file.size <= MAX_BYTES,
		width: Math.max(1, Math.round(width * scale)),
		height: Math.max(1, Math.round(height * scale))
	};
}

/** The file as a photo that can be shown, checked and sent; throws `UploadError`. */
export async function prepareUpload(file: File): Promise<Blob> {
	if (!looksLikeImage(file)) throw new UploadError('not_image');
	let bitmap: ImageBitmap;
	try {
		bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' });
	} catch {
		throw new UploadError('unsupported');
	}
	try {
		if (Math.min(bitmap.width, bitmap.height) < MIN_EDGE_PX) throw new UploadError('too_small');
		const { keep, width, height } = plan(file, bitmap.width, bitmap.height);
		if (keep) return file;
		const canvas = document.createElement('canvas');
		canvas.width = width;
		canvas.height = height;
		const ctx = canvas.getContext('2d');
		if (!ctx) throw new UploadError('unsupported');
		// A picture with transparent parts would turn black in a JPEG.
		ctx.fillStyle = '#fff';
		ctx.fillRect(0, 0, width, height);
		ctx.imageSmoothingQuality = 'high';
		ctx.drawImage(bitmap, 0, 0, width, height);
		const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, 'image/jpeg', 0.92));
		if (!blob) throw new UploadError('unsupported');
		return blob;
	} finally {
		bitmap.close();
	}
}
