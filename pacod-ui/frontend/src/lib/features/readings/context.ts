/**
 * The reading app's shared context: the agent's spec, in the UI locale.
 *
 * The (reading) layout sets it once; every screen and component reads its texts
 * through `t(key, fallback)`. The fallback is the compiled, neutral Paraglide
 * message; an agent's spec words the same key in its own voice (`texts`, or a
 * kind's `texts` for kind-specific copy). Paraglide cannot be overridden at run
 * time, which is why the override lives here.
 */
import { getContext, setContext } from 'svelte';
import {
	fill,
	kindOf,
	localized,
	type KindSpec,
	type ReadingSpec,
	type ReadingSpecInfo
} from './index';

const KEY = Symbol('reading-app');

export interface ReadingApp {
	readonly info: ReadingSpecInfo | null;
	readonly spec: ReadingSpec | null;
	readonly locale: string;
	/** The persona's wording for `key`, else `fallback`; `{name}` placeholders filled. */
	t(key: string, fallback: string, params?: Record<string, string | number>): string;
	/** A kind's own wording for `key`, else the agent's, else `fallback`. */
	kt(
		kind: KindSpec | undefined,
		key: string,
		fallback: string,
		params?: Record<string, string | number>
	): string;
	/** A localised text from the spec (a label, a hint, a caption). */
	l(texts: Record<string, string> | null | undefined, fallback?: string): string;
	kind(id: string): KindSpec | undefined;
}

export function readingApp(
	getInfo: () => ReadingSpecInfo | null,
	getLocale: () => string
): ReadingApp {
	const specText = (key: string) => getInfo()?.spec?.texts?.[key];
	return {
		get info() {
			return getInfo();
		},
		get spec() {
			return getInfo()?.spec ?? null;
		},
		get locale() {
			return getLocale();
		},
		t(key, fallback, params) {
			return fill(localized(specText(key), getLocale(), fallback), params);
		},
		kt(kind, key, fallback, params) {
			const own = kind?.texts?.[key];
			const text = own ? localized(own, getLocale()) : '';
			return text ? fill(text, params) : this.t(key, fallback, params);
		},
		l(texts, fallback = '') {
			return localized(texts, getLocale(), fallback);
		},
		kind(id) {
			return kindOf(getInfo()?.spec, id);
		}
	};
}

export function setReadingApp(app: ReadingApp): ReadingApp {
	return setContext(KEY, app);
}

/** The context the (reading) layout set; a neutral one outside it (e.g. in a test). */
export function useReadingApp(): ReadingApp {
	return (
		getContext<ReadingApp | undefined>(KEY) ??
		readingApp(
			() => null,
			() => 'en'
		)
	);
}
