/**
 * The picture of a draw: what a photo of it would show, made in the browser.
 *
 * It is stored as the reading's photo, for the archive, a shared link and every client that
 * shows one. The agent reads the draw itself, never this.
 */
import type { SymbolBox } from './index';

export interface Placed {
	/** The entry's picture; '' → its name on a plain ground. */
	src: string;
	name: string;
	reversed: boolean;
	/** As fractions of the frame (`frameOf`). */
	frame: SymbolBox;
}

/** The longest edge of the picture. */
export const PICTURE_PX = 1200;

/** Loaded and decoded, so that it can be shown or drawn at once; rejects when it cannot be. */
export async function loadPicture(src: string): Promise<HTMLImageElement> {
	const img = new Image();
	img.src = src;
	await img.decode();
	return img;
}

/** `aspect` is the frame's; the colours are the look's, resolved (a canvas knows no `var()`). */
export async function composeDraw(
	placed: Placed[],
	aspect: number,
	colours: { ground: string; plain: string; ink: string }
): Promise<Blob> {
	const pictures = await Promise.all(placed.map((p) => (p.src ? loadPicture(p.src) : null)));
	const canvas = document.createElement('canvas');
	canvas.width = Math.round(aspect >= 1 ? PICTURE_PX : PICTURE_PX * aspect);
	canvas.height = Math.round(aspect >= 1 ? PICTURE_PX / aspect : PICTURE_PX);
	const ctx = canvas.getContext('2d');
	if (!ctx) throw new Error('no canvas');
	ctx.fillStyle = colours.ground;
	ctx.fillRect(0, 0, canvas.width, canvas.height);
	ctx.imageSmoothingQuality = 'high';
	placed.forEach(({ name, reversed, frame }, i) => {
		const w = frame.w * canvas.width;
		const h = frame.h * canvas.height;
		ctx.save();
		ctx.translate((frame.x + frame.w / 2) * canvas.width, (frame.y + frame.h / 2) * canvas.height);
		if (reversed) ctx.rotate(Math.PI);
		const picture = pictures[i];
		if (picture) {
			ctx.drawImage(picture, -w / 2, -h / 2, w, h);
		} else {
			ctx.fillStyle = colours.plain;
			ctx.fillRect(-w / 2, -h / 2, w, h);
			ctx.fillStyle = colours.ink;
			ctx.textAlign = 'center';
			ctx.font = `600 ${Math.round(canvas.width / 48)}px sans-serif`;
			ctx.fillText(name, 0, 0, w * 0.9);
		}
		ctx.restore();
	});
	const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, 'image/jpeg', 0.9));
	if (!blob) throw new Error('no picture');
	return blob;
}
