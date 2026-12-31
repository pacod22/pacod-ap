/**
 * Admin readings console (reading agents) — Zod schemas + query/mutation factories.
 *
 *   GET    /api/v1/readings-admin              list (filters: profile_id, user_id, kind, status)
 *   GET    /api/v1/readings-admin/{id}         detail
 *   DELETE /api/v1/readings-admin/{id}         204
 *   POST   /api/v1/readings-admin/{id}/unshare 204
 *   GET/PATCH /api/v1/reading-config?profile_id=…
 *   GET/PUT   /api/v1/reading-config/spec?profile_id=…   the agent's reading spec
 *   GET       /api/v1/reading-config/libraries?profile_id=…   its libraries, with their size
 *   PUT       /api/v1/reading-config/library?profile_id=…     replace one library's entries
 *
 * Note the `readings-admin` path. The proxy routes by plain prefix, and
 * `/api/v1/readings` is the END-USER upload route on the chat api — a shared
 * prefix would send every photo upload to the admin container.
 *
 * Paths here omit the leading `/api`: `ApiClient` prepends it.
 */
import { createMutation, createQuery, useQueryClient } from '@tanstack/svelte-query';
import { z } from 'zod';
import { api } from '#lib/api/client.ts';
import { CallParamsSchema, templateKeys } from '#lib/features/llm-config/templates.ts';
import { DEFAULT_PROFILE_ID } from '#lib/features/profiles/queries.ts';

export const AdminReadingPhotoSchema = z.object({
	slot: z.number().int(),
	label: z.string().nullable().optional(),
	width: z.number().int(),
	height: z.number().int(),
	bytes: z.number().int(),
	quality: z.record(z.string(), z.unknown()).nullable().optional()
});

export const AdminReadingSchema = z.object({
	id: z.string(),
	profile_id: z.string(),
	user_id: z.string(),
	kind: z.string(),
	status: z.string(),
	language: z.string(),
	title: z.string().nullable().optional(),
	model: z.string().nullable().optional(),
	cost_usd: z.number().default(0),
	photo_count: z.number().int().default(0),
	audio_status: z.string().nullable().optional(),
	is_shared: z.boolean().default(false),
	created_at: z.string(),
	completed_at: z.string().nullable().optional(),
	error: z.string().nullable().optional()
});
export const AdminReadingListSchema = z.array(AdminReadingSchema);
export type AdminReading = z.infer<typeof AdminReadingSchema>;

export const AdminReadingDetailSchema = AdminReadingSchema.extend({
	question: z.string().nullable().optional(),
	result: z.record(z.string(), z.unknown()).nullable().optional(),
	photos: z.array(AdminReadingPhotoSchema).default([])
});
export type AdminReadingDetail = z.infer<typeof AdminReadingDetailSchema>;

export const ReadingConfigSchema = z.object({
	vision_model: z.string(),
	max_output_tokens: z.number().int(),
	max_photos: z.number().int(),
	max_upload_mb: z.number().int(),
	tts_enabled: z.boolean(),
	tts_model: z.string(),
	tts_voice: z.string(),
	share_enabled: z.boolean(),
	draft_ttl_hours: z.number().int(),
	retention_days: z.number().int(),
	vision_template: z.string().default('')
});
export const ReadingConfigStateSchema = z.object({
	effective: ReadingConfigSchema,
	env_default: ReadingConfigSchema,
	managed_fields: z.array(z.string()).default([]),
	// The vision call as sent, and whether a published version owns it.
	vision_params: CallParamsSchema.nullable().default(null),
	vision_managed: z.boolean().default(false)
});
export type ReadingConfig = z.infer<typeof ReadingConfigSchema>;
export type ReadingConfigState = z.infer<typeof ReadingConfigStateSchema>;

// ----- Filters -----------------------------------------------------------
export interface ReadingFilters {
	/** Admin scope: restrict to one agent (null/undefined = all). */
	profile_id?: string | null;
	user_id?: string;
	kind?: string;
	status?: string;
	limit?: number;
}

// ----- Cache keys --------------------------------------------------------
export const readingKeys = {
	all: ['readings-admin'] as const,
	list: (filters: ReadingFilters) => [...readingKeys.all, 'list', filters] as const,
	detail: (id: string) => [...readingKeys.all, 'detail', id] as const,
	config: (profileId: string | null) => ['reading-config', profileId] as const,
	spec: (profileId: string | null) => ['reading-config', profileId, 'spec'] as const,
	libraries: (profileId: string | null) => ['reading-config', profileId, 'libraries'] as const
};

// ----- The agent's reading spec (pacod-reading/1) --------------------------
export const ReadingSpecReadSchema = z.object({
	profile_id: z.string(),
	// The stored spec, prompts included; null when the agent has none yet.
	spec: z.record(z.string(), z.unknown()).nullable(),
	// {kind or kind.language: prompt} from `prompt.reading_…` settings, which win over the spec.
	prompt_overrides: z.record(z.string(), z.string()).default({})
});
export type ReadingSpecRead = z.infer<typeof ReadingSpecReadSchema>;

/** The stored prompts for a person: "leaf, stone (DE)". */
export const overrideNames = (overrides: Record<string, string>) =>
	Object.keys(overrides)
		.map((id) => id.replace(/\.(\w+)$/, (_, language: string) => ` (${language.toUpperCase()})`))
		.join(', ');

// ----- Its libraries (pacod-reading-library/1) ------------------------------
export const ReadingLibrarySchema = z.object({
	id: z.string(),
	label: z.record(z.string(), z.string()).default({}),
	// False: stored, but the spec does not name it (yet).
	in_spec: z.boolean().default(true),
	entries: z.number().int().default(0)
});
export const ReadingLibraryWriteSchema = z.object({
	id: z.string(),
	entries: z.number().int(),
	// What the spec does not know of the file: it is stored, but not shown.
	warnings: z.array(z.string()).default([])
});

/** Pydantic's error list from a refused spec (422 `invalid_reading_spec`) or library. */
export interface SpecProblem {
	where: string;
	message: string;
}

export function specProblems(body: unknown): { message: string; problems: SpecProblem[] } | null {
	const detail = (body as { detail?: unknown } | null)?.detail as
		| { code?: string; message?: string; errors?: { loc?: unknown[]; msg?: string }[] }
		| undefined;
	if (detail?.code !== 'invalid_reading_spec' && detail?.code !== 'invalid_reading_library') {
		return null;
	}
	return {
		message: detail.message ?? '',
		problems: (detail.errors ?? []).map((e) => ({
			where: (e.loc ?? []).join('.'),
			message: e.msg ?? ''
		}))
	};
}

// ----- Queries -----------------------------------------------------------
export function createReadingListQuery(filters: ReadingFilters = {}) {
	const params = new URLSearchParams();
	if (filters.profile_id) params.set('profile_id', filters.profile_id);
	if (filters.user_id) params.set('user_id', filters.user_id);
	if (filters.kind) params.set('kind', filters.kind);
	if (filters.status) params.set('status', filters.status);
	params.set('limit', String(filters.limit ?? 100));

	return createQuery({
		queryKey: readingKeys.list(filters),
		queryFn: async () =>
			AdminReadingListSchema.parse(await api.get<unknown>(`/v1/readings-admin?${params}`))
	});
}

/** Always returns a query; `null` simply leaves it disabled, so the caller can
 *  hold one store rather than a nullable one. */
export function createReadingDetailQuery(id: string | null) {
	return createQuery({
		queryKey: readingKeys.detail(id ?? ''),
		queryFn: async () =>
			AdminReadingDetailSchema.parse(await api.get<unknown>(`/v1/readings-admin/${id}`)),
		enabled: !!id
	});
}

/**
 * The reading agent the admin Readings page's settings and spec belong to: the
 * top-bar scope when that is a reading agent. `null` under "All profiles", or
 * when the scope is another kind of agent: the page then asks which reading agent
 * rather than showing (and saving) a chat agent's reading settings.
 */
export function scopedReadingAgent<T extends { id: string; ui_kind?: string }>(
	profiles: readonly T[],
	scope: string | null
): T | null {
	if (!scope) return null;
	return profiles.find((p) => p.id === scope && p.ui_kind === 'reading') ?? null;
}

/** `enabled: false` sends nothing (the spec route refuses an agent that is not a
 *  reading agent). */
export function createReadingConfigQuery(profileId: string | null, enabled = true) {
	const qs = `?profile_id=${encodeURIComponent(profileId ?? DEFAULT_PROFILE_ID)}`;
	return createQuery({
		queryKey: readingKeys.config(profileId),
		queryFn: async () =>
			ReadingConfigStateSchema.parse(await api.get<unknown>(`/v1/reading-config${qs}`)),
		enabled
	});
}

export function createReadingSpecQuery(profileId: string | null, enabled = true) {
	const qs = `?profile_id=${encodeURIComponent(profileId ?? DEFAULT_PROFILE_ID)}`;
	return createQuery({
		queryKey: readingKeys.spec(profileId),
		queryFn: async () =>
			ReadingSpecReadSchema.parse(await api.get<unknown>(`/v1/reading-config/spec${qs}`)),
		enabled
	});
}

export function createReadingLibrariesQuery(profileId: string | null, enabled = true) {
	const qs = `?profile_id=${encodeURIComponent(profileId ?? DEFAULT_PROFILE_ID)}`;
	return createQuery({
		queryKey: readingKeys.libraries(profileId),
		queryFn: async () =>
			z
				.array(ReadingLibrarySchema)
				.parse(await api.get<unknown>(`/v1/reading-config/libraries${qs}`)),
		enabled
	});
}

// ----- Mutations ---------------------------------------------------------
export function replaceReadingLibraryMutation() {
	const qc = useQueryClient();
	return createMutation({
		mutationFn: async ({ profileId, library }: { profileId: string | null; library: unknown }) => {
			const qs = `?profile_id=${encodeURIComponent(profileId ?? DEFAULT_PROFILE_ID)}`;
			return ReadingLibraryWriteSchema.parse(
				await api.put<unknown>(`/v1/reading-config/library${qs}`, library)
			);
		},
		onSuccess: (_r, { profileId }) =>
			qc.invalidateQueries({ queryKey: readingKeys.libraries(profileId) })
	});
}

export function replaceReadingSpecMutation() {
	const qc = useQueryClient();
	return createMutation({
		mutationFn: async ({ profileId, spec }: { profileId: string | null; spec: unknown }) => {
			const qs = `?profile_id=${encodeURIComponent(profileId ?? DEFAULT_PROFILE_ID)}`;
			return ReadingSpecReadSchema.parse(
				await api.put<unknown>(`/v1/reading-config/spec${qs}`, spec)
			);
		},
		onSuccess: (_r, { profileId }) => {
			void qc.invalidateQueries({ queryKey: readingKeys.libraries(profileId) });
			// The Prompts page shows the spec's prompts (features/agent-prompts, promptKeys).
			void qc.invalidateQueries({ queryKey: ['agent-prompts'] });
			return qc.invalidateQueries({ queryKey: readingKeys.spec(profileId) });
		}
	});
}

export function deleteReadingMutation() {
	const qc = useQueryClient();
	return createMutation({
		mutationFn: async (id: string) => {
			await api.delete<void>(`/v1/readings-admin/${id}`);
			return id;
		},
		onSuccess: () => qc.invalidateQueries({ queryKey: readingKeys.all })
	});
}

export function unshareReadingMutation() {
	const qc = useQueryClient();
	return createMutation({
		mutationFn: async (id: string) => {
			await api.post<void>(`/v1/readings-admin/${id}/unshare`, {});
			return id;
		},
		onSuccess: () => qc.invalidateQueries({ queryKey: readingKeys.all })
	});
}

export function updateReadingConfigMutation() {
	const qc = useQueryClient();
	return createMutation({
		mutationFn: async ({
			profileId,
			patch
		}: {
			profileId: string | null;
			patch: Partial<ReadingConfig>;
		}) => {
			const qs = `?profile_id=${encodeURIComponent(profileId ?? DEFAULT_PROFILE_ID)}`;
			return ReadingConfigStateSchema.parse(
				await api.patch<unknown>(`/v1/reading-config${qs}`, patch)
			);
		},
		onSuccess: (_r, { profileId }) => {
			void qc.invalidateQueries({ queryKey: templateKeys.all });
			return qc.invalidateQueries({ queryKey: readingKeys.config(profileId) });
		}
	});
}
