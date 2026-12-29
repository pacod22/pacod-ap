/**
 * Whether the "get the app" page (/app) has anything to offer: a current build
 * or a store link (admin → App releases). The reading app's footer links /app
 * only then, so a site without an app never shows a link to an empty page.
 *
 * Asked of the API at most once a minute per server: the footer is on every
 * reading screen, and a minute's lag after a first publish costs nothing. A
 * failed answer is not cached (the last known one stands, else "no").
 */
import { PublicAppInfoSchema } from '#lib/features/app-releases/public.ts';

const TTL_MS = 60_000;

let cached: { at: number; offered: boolean } | null = null;

export async function appOffered(
	apiFetch: (path: string) => Promise<Response>,
	now: number = Date.now()
): Promise<boolean> {
	if (cached && now - cached.at < TTL_MS) return cached.offered;
	try {
		const res = await apiFetch('/api/v1/public/app-releases/current');
		if (!res.ok) return cached?.offered ?? false;
		const info = PublicAppInfoSchema.parse(await res.json());
		const offered = !!(info.current || info.play_store_url || info.app_store_url);
		cached = { at: now, offered };
		return offered;
	} catch {
		return cached?.offered ?? false;
	}
}

/** Tests only. */
export function resetAppOffer(): void {
	cached = null;
}
