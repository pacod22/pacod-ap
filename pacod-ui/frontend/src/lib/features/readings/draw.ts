/**
 * A draw on the screen: the kind's library as a deck, shuffled and drawn from, one entry for
 * each place of the kind's layout (`KindSpec.draw`; pacod-api app/readings/drawn.py).
 *
 * The whole deck, which way up each entry lies included, is settled by the shuffle, before
 * anything is drawn: the one that is taken is the one that lay there.
 */
import type { DrawnThing, LayoutSpec, PositionSpec, SymbolBox } from './index';

/** One entry of the deck, face down. */
export interface Face {
	entry: string;
	reversed: boolean;
}

/** A whole number from 0 up to, but not including, `below`; each as likely as the others. */
export type RandomInt = (below: number) => number;

const RANGE = 2 ** 32;

export const randomInt: RandomInt = (below) => {
	// The numbers past the last whole multiple of `below` would favour the small results.
	const limit = RANGE - (RANGE % below);
	const n = new Uint32Array(1);
	do crypto.getRandomValues(n);
	while (n[0] >= limit);
	return n[0] % below;
};

/** The deck in a random order, each entry upside down with the chance `reversed` (0..1). */
export function shuffle(
	entries: string[],
	reversed: number,
	random: RandomInt = randomInt
): Face[] {
	const deck = [...entries];
	for (let i = deck.length - 1; i > 0; i--) {
		const j = random(i + 1);
		[deck[i], deck[j]] = [deck[j], deck[i]];
	}
	return deck.map((entry) => ({ entry, reversed: random(1000) < reversed * 1000 }));
}

/** What was drawn, in the order of the places. `taken` are the places in the deck. */
export function drawnThings(layout: LayoutSpec, deck: Face[], taken: number[]): DrawnThing[] {
	return taken
		.slice(0, layout.positions.length)
		.map((at, i) => ({ position: layout.positions[i].id, ...deck[at] }));
}

/** Where a thing of `aspect` lies in its place, as fractions of the frame: as large as fits,
 *  centred. The server marks it by the same rule (`frame` in drawn.py). */
export function frameOf(
	place: Pick<PositionSpec, 'x' | 'y' | 'w' | 'h'>,
	layout: Pick<LayoutSpec, 'aspect'>,
	aspect: number
): SymbolBox {
	const h = Math.min(place.h, (place.w * layout.aspect) / aspect);
	const w = (h * aspect) / layout.aspect;
	return { x: place.x + (place.w - w) / 2, y: place.y + (place.h - h) / 2, w, h };
}

/** Where the focus goes in the deck with an arrow key, Home or End; null for any other key. */
export function moveInDeck(
	key: string,
	from: number,
	total: number,
	columns: number
): number | null {
	const to: Record<string, number> = {
		ArrowLeft: from - 1,
		ArrowRight: from + 1,
		ArrowUp: from - columns,
		ArrowDown: from + columns,
		Home: 0,
		End: total - 1
	};
	if (!(key in to)) return null;
	return to[key] >= 0 && to[key] < total ? to[key] : from;
}
