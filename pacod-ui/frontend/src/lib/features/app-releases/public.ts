/**
 * The "get the app" page's (/app) view of the backend —
 * `GET /api/v1/public/app-releases/current` (no auth) and the signed-in
 * download URL `/api/v1/app-releases/{id}/apk`.
 */
import { z } from 'zod';

export const PublicAppReleaseSchema = z.object({
	id: z.number().int(),
	version_name: z.string(),
	version_code: z.number().int(),
	min_sdk: z.number().int().nullable().default(null),
	bytes: z.number().int(),
	sha256: z.string(),
	notes: z.record(z.string(), z.string()).default({}),
	released_at: z.string().nullable().default(null)
});
export type PublicAppRelease = z.infer<typeof PublicAppReleaseSchema>;

export const PublicAppInfoSchema = z.object({
	apk_enabled: z.boolean(),
	play_store_url: z.string().default(''),
	app_store_url: z.string().default(''),
	// Null when nothing is published or the APK download is switched off.
	current: PublicAppReleaseSchema.nullable().default(null)
});
export type PublicAppInfo = z.infer<typeof PublicAppInfoSchema>;

export function apkDownloadUrl(id: number): string {
	return `/api/v1/app-releases/${id}/apk`;
}
