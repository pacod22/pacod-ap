/**
 * The Android app's releases (APKs), store links and download name — admin console.
 *
 *   GET    /api/v1/app-releases-admin                      releases + settings
 *   PATCH  /api/v1/app-releases-admin/settings             store links, APK switch, file name
 *   POST   /api/v1/app-releases-admin/uploads              → {upload_id, chunk_bytes}
 *   PUT    /api/v1/app-releases-admin/uploads/{id}?offset= raw chunk
 *   POST   /api/v1/app-releases-admin/uploads/{id}/complete
 *   DELETE /api/v1/app-releases-admin/uploads/{id}         abort
 *   PATCH  /api/v1/app-releases-admin/{id}                 notes
 *   POST   /api/v1/app-releases-admin/{id}/publish
 *   DELETE /api/v1/app-releases-admin/{id}
 *   GET    /api/v1/app-releases-admin/{id}/apk             admin download
 *
 * The `-admin` suffix matters: the proxy routes by plain prefix and
 * `/api/v1/app-releases/…` is the END-USER download route on the chat api.
 *
 * Uploads are CHUNKED because one APK (60–110 MB) cannot cross the SvelteKit
 * proxy in one request (adapter-node's 50 MiB BODY_SIZE_LIMIT, Node's 300 s
 * request timeout). Paths here omit the leading `/api`: `ApiClient` prepends it.
 */
import { createMutation, createQuery, useQueryClient } from '@tanstack/svelte-query';
import { z } from 'zod';
import { api, ApiError } from '#lib/api/client.ts';

export const NOTE_LANGUAGES = ['en', 'bg', 'de', 'ru'] as const;
export type NoteLanguage = (typeof NOTE_LANGUAGES)[number];

export const AppReleaseSchema = z.object({
	id: z.number().int(),
	package_name: z.string(),
	version_name: z.string(),
	version_code: z.number().int(),
	min_sdk: z.number().int().nullable().default(null),
	bytes: z.number().int(),
	sha256: z.string(),
	notes: z.record(z.string(), z.string()).default({}),
	is_current: z.boolean(),
	download_count: z.number().int().default(0),
	uploaded_by: z.string().nullable().default(null),
	published_at: z.string().nullable().default(null),
	created_at: z.string()
});
export type AppRelease = z.infer<typeof AppReleaseSchema>;

export const MobileAppSettingsSchema = z.object({
	play_store_url: z.string(),
	app_store_url: z.string(),
	apk_enabled: z.boolean(),
	// What a download is saved as; `{version}` is the build's versionName.
	file_name: z.string().default('app-{version}.apk')
});
export type MobileAppSettings = z.infer<typeof MobileAppSettingsSchema>;

export const AppReleaseListSchema = z.object({
	releases: z.array(AppReleaseSchema),
	settings: MobileAppSettingsSchema,
	// APP_RELEASE_PACKAGE_NAME: the package every upload must carry; '' = any.
	package_name: z.string(),
	max_mb: z.number().int()
});
export type AppReleaseList = z.infer<typeof AppReleaseListSchema>;

const UploadStartedSchema = z.object({
	upload_id: z.string(),
	chunk_bytes: z.number().int().positive(),
	max_bytes: z.number().int().positive()
});
const UploadProgressSchema = z.object({ received: z.number().int() });

const BASE = '/v1/app-releases-admin';

export const appReleaseKeys = {
	all: ['app-releases-admin'] as const
};

/** The backend's `{detail: {code, message}}` → a readable line. */
export function errorMessage(e: unknown): string {
	if (e instanceof ApiError) {
		const detail = (e.body as { detail?: unknown } | undefined)?.detail;
		if (detail && typeof detail === 'object' && 'message' in detail) {
			return String((detail as { message: unknown }).message);
		}
		if (typeof detail === 'string') return detail;
		return `${e.status}`;
	}
	return e instanceof Error ? e.message : String(e);
}

export function createAppReleaseListQuery() {
	return createQuery({
		queryKey: appReleaseKeys.all,
		queryFn: async () => AppReleaseListSchema.parse(await api.get<unknown>(BASE))
	});
}

export function updateMobileAppSettingsMutation() {
	const qc = useQueryClient();
	return createMutation({
		mutationFn: async (patch: Partial<MobileAppSettings>) =>
			MobileAppSettingsSchema.parse(await api.patch<unknown>(`${BASE}/settings`, patch)),
		onSuccess: () => qc.invalidateQueries({ queryKey: appReleaseKeys.all })
	});
}

export function publishReleaseMutation() {
	const qc = useQueryClient();
	return createMutation({
		mutationFn: async (id: number) =>
			AppReleaseSchema.parse(await api.post<unknown>(`${BASE}/${id}/publish`, {})),
		onSuccess: () => qc.invalidateQueries({ queryKey: appReleaseKeys.all })
	});
}

export function updateReleaseNotesMutation() {
	const qc = useQueryClient();
	return createMutation({
		mutationFn: async ({ id, notes }: { id: number; notes: Record<string, string> }) =>
			AppReleaseSchema.parse(await api.patch<unknown>(`${BASE}/${id}`, { notes })),
		onSuccess: () => qc.invalidateQueries({ queryKey: appReleaseKeys.all })
	});
}

export function deleteReleaseMutation() {
	const qc = useQueryClient();
	return createMutation({
		mutationFn: async (id: number) => {
			await api.delete<void>(`${BASE}/${id}`);
			return id;
		},
		onSuccess: () => qc.invalidateQueries({ queryKey: appReleaseKeys.all })
	});
}

export function releaseDownloadUrl(id: number): string {
	return `/api${BASE}/${id}/apk`;
}

// ----- Chunked upload ------------------------------------------------------

export interface UploadOptions {
	notes: Record<string, string>;
	publish: boolean;
	onProgress?: (sent: number, total: number) => void;
	signal?: AbortSignal;
}

async function putChunk(uploadId: string, offset: number, blob: Blob, signal?: AbortSignal) {
	// Raw fetch, not ApiClient: it would stamp Content-Type: application/json.
	const res = await fetch(`/api${BASE}/uploads/${uploadId}?offset=${offset}`, {
		method: 'PUT',
		body: blob,
		headers: { 'Content-Type': 'application/octet-stream', Accept: 'application/json' },
		credentials: 'same-origin',
		signal
	});
	const body = await res.json().catch(() => ({}));
	if (res.status === 409 && typeof body?.detail?.received === 'number') {
		// The server already has more (or less) than we thought — e.g. a chunk
		// whose response was lost. Resume from what it actually holds.
		return body.detail.received as number;
	}
	if (!res.ok) throw new ApiError(res.status, res.statusText, body);
	return UploadProgressSchema.parse(body).received;
}

/**
 * Send `file` in server-sized chunks, then ask the server to validate it and
 * create the release. A transient failure on a chunk is retried (3 attempts,
 * resuming from the server-reported size); cancelling aborts and discards the
 * server-side partial.
 */
export async function uploadApk(file: File, opts: UploadOptions): Promise<AppRelease> {
	const started = UploadStartedSchema.parse(await api.post<unknown>(`${BASE}/uploads`, {}));
	if (file.size > started.max_bytes) {
		await api.delete<void>(`${BASE}/uploads/${started.upload_id}`).catch(() => {});
		throw new Error(`The file exceeds ${Math.round(started.max_bytes / 1024 / 1024)} MB.`);
	}
	const { upload_id: uploadId, chunk_bytes: chunk } = started;
	try {
		let offset = 0;
		let failures = 0;
		while (offset < file.size) {
			try {
				offset = await putChunk(uploadId, offset, file.slice(offset, offset + chunk), opts.signal);
				failures = 0;
				opts.onProgress?.(offset, file.size);
			} catch (e) {
				if (opts.signal?.aborted || (e instanceof ApiError && e.status < 500)) throw e;
				if (++failures >= 3) throw e;
				// Ask where the server is before retrying — the chunk may have landed.
				const progress = UploadProgressSchema.parse(
					await api.get<unknown>(`${BASE}/uploads/${uploadId}`)
				);
				offset = progress.received;
			}
		}
		return AppReleaseSchema.parse(
			await api.post<unknown>(`${BASE}/uploads/${uploadId}/complete`, {
				expected_bytes: file.size,
				notes: opts.notes,
				publish: opts.publish
			})
		);
	} catch (e) {
		// A rejected APK is discarded server-side already; this covers cancel and
		// network failure so the partial does not wait 24 h for the sweep.
		await api.delete<void>(`${BASE}/uploads/${uploadId}`).catch(() => {});
		throw e;
	}
}
