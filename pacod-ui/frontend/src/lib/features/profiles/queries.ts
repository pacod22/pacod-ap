/**
 * Profiles (agents) feature — server-state queries and mutations.
 *
 * Talks to the pacod-api admin API:
 *   GET    /api/v1/profiles              → list[ProfileRead]
 *   POST   /api/v1/profiles              → ProfileRead   (superuser)
 *   PATCH  /api/v1/profiles/{id}         → ProfileRead   (superuser)
 *   DELETE /api/v1/profiles/{id}         → 204           (superuser)
 *
 * The profiles as the gateway's registered agents (admin, read only):
 *   GET    /api/v1/gateway/agents        → GatewayAgents
 *
 * Assignment (mirrors user_roles):
 *   GET    /api/v1/users/{id}/profiles          → list[UserProfileRead]
 *   POST   /api/v1/users/{id}/profiles          → UserProfileRead
 *   DELETE /api/v1/users/{id}/profiles/{pid}    → 204
 */

import { createMutation, createQuery, useQueryClient } from '@tanstack/svelte-query';
import { z } from 'zod';
import { PUBLIC_DEFAULT_PROFILE_ID } from '$app/env/public';
import { api } from '#lib/api/client.ts';

/**
 * The platform's default profile: the generic `starter` demo agent, unless the
 * deployment names another (PUBLIC_DEFAULT_PROFILE_ID, set with the API's
 * DEFAULT_PROFILE_ID). Mirrors `DEFAULT_PROFILE_ID` in `app/core/db_models.py` —
 * the id every other agent shape follows (id === slug === one lowercase word).
 * Admin pages fall back to it when no scope is selected; it is the one profile
 * that can never be deleted.
 */
export const DEFAULT_PROFILE_ID = PUBLIC_DEFAULT_PROFILE_ID?.trim() || 'starter';

// ----- Schemas (mirror admin_api/schemas.py ProfileRead) ----------------
export const ProfileSchema = z.object({
	id: z.string(),
	slug: z.string(),
	name: z.string(),
	short_name_en: z.string().nullish(),
	short_name_bg: z.string().nullish(),
	short_name_de: z.string().nullish(),
	short_name_ru: z.string().nullish(),
	description: z.string().nullable(),
	topic_name: z.string(),
	topic_description_bg: z.string().nullable(),
	topic_description_en: z.string().nullable(),
	legal_year: z.number().int(),
	languages: z.string(),
	base_collection: z.string(),
	curated_collection: z.string(),
	// Which front-end drives this agent: 'chat' (conversational RAG) or 'reading'
	// (photos in, one structured reading out: routes/(reading)).
	ui_kind: z.string().default('chat'),
	is_active: z.boolean(),
	created_at: z.string(),
	updated_at: z.string()
});
export type Profile = z.infer<typeof ProfileSchema>;

export const ProfileListSchema = z.array(ProfileSchema);

export const ProfileCreateSchema = z.object({
	slug: z
		.string()
		.min(1)
		.max(64)
		.regex(/^[a-z0-9][a-z0-9-]*$/, 'lowercase letters, digits and hyphens only'),
	name: z.string().min(1).max(128),
	short_name_en: z.string().max(64).nullish(),
	short_name_bg: z.string().max(64).nullish(),
	short_name_de: z.string().max(64).nullish(),
	short_name_ru: z.string().max(64).nullish(),
	description: z.string().nullable().optional(),
	topic_name: z.string().max(64).default('general'),
	topic_description_bg: z.string().nullable().optional(),
	topic_description_en: z.string().nullable().optional(),
	legal_year: z.number().int().min(2000).max(2100).default(2026),
	languages: z.string().max(64).default('bg,en'),
	ui_kind: z.enum(['chat', 'reading']).default('chat')
});
export type ProfileCreateInput = z.infer<typeof ProfileCreateSchema>;

export type ProfileUpdateInput = Partial<Omit<ProfileCreateInput, 'slug'> & { is_active: boolean }>;

// ----- My profiles (user-facing chat agent list) ------------------------
// Mirrors the backend GET /api/v1/my-profiles payload: the agents the current
// user may chat with. Lighter than ProfileRead — just what the sidebar needs.
export const MyProfileSchema = z.object({
	id: z.string(),
	slug: z.string(),
	name: z.string(),
	short_name_en: z.string().nullish(),
	short_name_bg: z.string().nullish(),
	short_name_de: z.string().nullish(),
	short_name_ru: z.string().nullish(),
	description: z.string().nullable(),
	legal_year: z.number().int(),
	// Which front-end drives this agent. Defaulted so an older backend (which
	// does not send the field) still parses as a chat agent.
	ui_kind: z.string().default('chat'),
	// Agent editor (admins only ever see non-'prod' values): 'dev' = not yet
	// released to users; has_dev_deployment = an admin can chat with the dev
	// version (agent_variant='dev'). Defaulted for older backends.
	release_state: z.string().default('prod'),
	has_dev_deployment: z.boolean().default(false)
});
export const MyProfileListSchema = z.array(MyProfileSchema);
export type MyProfile = z.infer<typeof MyProfileSchema>;

/**
 * The agents that belong in the CHAT surfaces: the sidebar and the /chat picker. A
 * reading agent is a real profile (prompts, config, usage) but has no conversation
 * to open; the reading app lists those. Filtering here rather than in the API keeps
 * `my-profiles` the full list of what the user may use, for every front end.
 */
export function chatProfiles<T extends { ui_kind?: string }>(profiles: T[]): T[] {
	return profiles.filter((p) => (p.ui_kind ?? 'chat') === 'chat');
}

/** The reading agents among a user's profiles (the reading app's chooser). */
export function readingProfiles<T extends { ui_kind?: string }>(profiles: T[]): T[] {
	return profiles.filter((p) => p.ui_kind === 'reading');
}

// Resolve the short display label for a profile in the active UI locale, falling
// back to the English short name, then the full name. Works for both ProfileRead
// and MyProfile (both carry the per-locale short_name_* fields + name). Used by
// the sidebar, chat picker and admin scope selector so all show one consistent
// label. Kept locale-agnostic — the caller passes getLocale().
export interface ShortNamed {
	name: string;
	short_name_en?: string | null;
	short_name_bg?: string | null;
	short_name_de?: string | null;
	short_name_ru?: string | null;
}
export function shortNameFor(p: ShortNamed, locale: string): string {
	const localized = (p as unknown as Record<string, unknown>)[`short_name_${locale}`];
	return (typeof localized === 'string' && localized) || p.short_name_en || p.name;
}

// ----- Assignment schema -------------------------------------------------
export const UserProfileSchema = z.object({
	user_id: z.string(),
	profile_id: z.string(),
	profile_slug: z.string(),
	profile_name: z.string(),
	granted_at: z.string()
});
export const UserProfileListSchema = z.array(UserProfileSchema);
export type UserProfile = z.infer<typeof UserProfileSchema>;

// ----- The gateway's agents (mirrors admin_api/routes/gateway.py) --------
// Where each profile stands at pacod-gw: its own registered agent bound to pacod-ap's keys
// (`bound`), or on the fallback agent (`pending`, `name_unfit`, `conflict`); `orphaned` is an
// agent pacod-ap made for a profile since deleted. `gw_status` is the agent's status there
// (`disabled` = the console's kill switch).
export const GatewayAgentStateSchema = z.enum([
	'bound',
	'pending',
	'name_unfit',
	'conflict',
	'orphaned'
]);
export type GatewayAgentState = z.infer<typeof GatewayAgentStateSchema>;

export const GatewayAgentSchema = z.object({
	profile_id: z.string(),
	slug: z.string().nullable(),
	name: z.string(),
	state: GatewayAgentStateSchema,
	gw_status: z.string().nullable()
});
export type GatewayAgent = z.infer<typeof GatewayAgentSchema>;

export const GatewayAgentsSchema = z.object({
	// registered | labels | null (never published: every call names the fallback)
	mode: z.enum(['registered', 'labels']).nullable(),
	fallback: z.string(),
	published_at: z.string().nullable(),
	last_error: z.string().nullable(),
	gateway_error: z.string().nullable(),
	agents: z.array(GatewayAgentSchema)
});
export type GatewayAgents = z.infer<typeof GatewayAgentsSchema>;

export type GatewayBadge = {
	kind: 'ok' | 'muted' | 'warn' | 'danger';
	label: string;
	title: string;
};

type GatewayBadgeMessages = {
	bound: string;
	pending: string;
	nameUnfit: string;
	conflict: string;
	disabled: string;
	label: string;
	boundTitle: string;
	pendingTitle: string;
	nameUnfitTitle: string;
	conflictTitle: string;
	disabledTitle: string;
	labelTitle: string;
};

/**
 * The badge a profile gets on the profiles page, or null when the gateway's view is not known
 * (the route did not answer). A switched-off agent shows as such whatever its binding; in
 * `labels` mode (no registered agents for pacod-ap yet) every profile is a label.
 */
export function gatewayBadge(
	view: GatewayAgents | undefined,
	profileId: string,
	t: GatewayBadgeMessages
): GatewayBadge | null {
	if (!view) return null;
	const a = view.agents.find((x) => x.profile_id === profileId);
	if (a?.gw_status === 'disabled') {
		return { kind: 'danger', label: t.disabled, title: t.disabledTitle };
	}
	if (view.mode === 'labels') return { kind: 'muted', label: t.label, title: t.labelTitle };
	switch (a?.state) {
		case 'bound':
			return { kind: 'ok', label: t.bound, title: t.boundTitle };
		case 'name_unfit':
			return { kind: 'muted', label: t.nameUnfit, title: t.nameUnfitTitle };
		case 'conflict':
			return { kind: 'warn', label: t.conflict, title: t.conflictTitle };
		default:
			return { kind: 'muted', label: t.pending, title: t.pendingTitle };
	}
}

// ----- Cache keys --------------------------------------------------------
export const profileKeys = {
	all: ['profiles'] as const,
	lists: () => [...profileKeys.all, 'list'] as const,
	gatewayAgents: () => [...profileKeys.all, 'gateway-agents'] as const,
	assignments: (userId: string) => ['user-profiles', userId] as const
};

// ----- Queries -----------------------------------------------------------
export function profilesQuery(enabled = true) {
	return createQuery({
		queryKey: profileKeys.lists(),
		queryFn: async () => ProfileListSchema.parse(await api.get<unknown>('/v1/profiles')),
		enabled
	});
}

export function gatewayAgentsQuery(enabled = true) {
	return createQuery({
		queryKey: profileKeys.gatewayAgents(),
		queryFn: async () => GatewayAgentsSchema.parse(await api.get<unknown>('/v1/gateway/agents')),
		enabled,
		// Display only: a gateway that is away leaves the badges out, never the page.
		retry: false
	});
}

export function userProfilesQuery(userId: string) {
	return createQuery({
		queryKey: profileKeys.assignments(userId),
		queryFn: async () =>
			UserProfileListSchema.parse(await api.get<unknown>(`/v1/users/${userId}/profiles`))
	});
}

// ----- Mutations ---------------------------------------------------------
export function createProfileMutation() {
	const qc = useQueryClient();
	return createMutation({
		mutationFn: async (input: ProfileCreateInput) =>
			ProfileSchema.parse(await api.post<unknown>('/v1/profiles', input)),
		onSuccess: () => qc.invalidateQueries({ queryKey: profileKeys.all })
	});
}

export function updateProfileMutation() {
	const qc = useQueryClient();
	return createMutation({
		mutationFn: async ({ id, patch }: { id: string; patch: ProfileUpdateInput }) =>
			ProfileSchema.parse(await api.patch<unknown>(`/v1/profiles/${id}`, patch)),
		onSuccess: () => qc.invalidateQueries({ queryKey: profileKeys.lists() })
	});
}

export function deleteProfileMutation() {
	const qc = useQueryClient();
	return createMutation({
		mutationFn: async (id: string) => {
			await api.delete<void>(`/v1/profiles/${id}`);
			return id;
		},
		onSuccess: () => qc.invalidateQueries({ queryKey: profileKeys.lists() })
	});
}

export function assignProfileMutation() {
	const qc = useQueryClient();
	return createMutation({
		mutationFn: async ({ userId, profileId }: { userId: string; profileId: string }) =>
			UserProfileSchema.parse(
				await api.post<unknown>(`/v1/users/${userId}/profiles`, { profile_id: profileId })
			),
		onSuccess: (_r, { userId }) =>
			qc.invalidateQueries({ queryKey: profileKeys.assignments(userId) })
	});
}

export function removeProfileMutation() {
	const qc = useQueryClient();
	return createMutation({
		mutationFn: async ({ userId, profileId }: { userId: string; profileId: string }) => {
			await api.delete<void>(`/v1/users/${userId}/profiles/${profileId}`);
			return { userId, profileId };
		},
		onSuccess: (_r, { userId }) =>
			qc.invalidateQueries({ queryKey: profileKeys.assignments(userId) })
	});
}
