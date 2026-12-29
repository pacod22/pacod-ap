import type { LayoutServerLoad } from './$types';
import type { ReadingSpecInfo } from '#lib/features/readings/index.ts';
import { appOffered } from '#lib/server/app-offer.ts';
import { logger } from '#lib/server/logger.ts';
import { site } from '#lib/server/site.ts';

export interface ReadingAgent {
	id: string;
	name: string;
	description: string | null;
	release_state: string;
}

export interface QuotaView {
	request_enabled: boolean;
	request_remaining: number;
	request_period: string;
}

/**
 * The reading app's agent, its spec and the visitor's allowance, for every
 * screen of the (reading) group.
 *
 * The agent is one of the visitor's reading agents (`/my-profiles`, ui_kind
 * 'reading'): the one `?agent=` names (an agent-editor test link, with
 * `?agent_variant=dev` for its dev deployment, which the API allows admins
 * only), else the site's `reading_agent` (site.json), else the first released
 * one, else the first. A signed-out visitor gets no agent and sees the door;
 * `signedIn` is reported separately because being signed in and having a
 * reading agent are two different facts.
 *
 * `info` is the agent's spec. Without an agent (signed out, or signed in with
 * none) it is the site's own `reading_agent`'s public spec, so that the door
 * wears that agent's look and words: there is no other agent to take them from.
 * Only a released reading agent's is public (`/api/v1/public/reading-spec`).
 *
 * Everything here is best-effort: a failed read must not take a screen down,
 * and the API enforces the quota whatever is displayed. `appOffered`: whether
 * the footer links the "get the app" page (lib/server/app-offer.ts).
 */
export const load: LayoutServerLoad = async ({ locals, url }) => {
	const variant: 'prod' | 'dev' = url.searchParams.get('agent_variant') === 'dev' ? 'dev' : 'prod';
	const rid = locals.rid;
	const offered = appOffered(locals.apiFetch);
	const own = site().readingAgent;
	const siteSpec = (): Promise<ReadingSpecInfo | null> =>
		own
			? locals
					.apiFetch(`/api/v1/public/reading-spec/${encodeURIComponent(own)}`)
					.then(async (res) => {
						if (res.ok) return (await res.json()) as ReadingSpecInfo;
						logger.warn('reading.site_spec.not_ok', { request_id: rid, status: res.status });
						return null;
					})
					.catch((err) => {
						logger.warn('reading.site_spec.failed', { request_id: rid, error: String(err) });
						return null;
					})
			: Promise.resolve(null);
	if (!locals.user) {
		const [info, appOffer] = await Promise.all([siteSpec(), offered]);
		return {
			signedIn: false,
			agents: [],
			agent: null,
			variant,
			info,
			quota: null,
			appOffered: appOffer
		};
	}
	const wanted = url.searchParams.get('agent');

	const agents = await locals
		.apiFetch('/api/v1/my-profiles')
		.then(async (res) => {
			if (!res.ok) {
				logger.warn('reading.my_profiles.not_ok', { request_id: rid, status: res.status });
				return [];
			}
			const all = (await res.json()) as (ReadingAgent & { ui_kind?: string })[];
			return all.filter((p) => p.ui_kind === 'reading');
		})
		.catch((err) => {
			logger.warn('reading.my_profiles.failed', { request_id: rid, error: String(err) });
			return [] as ReadingAgent[];
		});
	const agent =
		agents.find((p) => p.id === wanted) ??
		(own ? agents.find((p) => p.id === own) : undefined) ??
		agents.find((p) => p.release_state !== 'dev') ??
		agents[0] ??
		null;

	const [info, quota] = await Promise.all([
		agent
			? locals
					.apiFetch(
						`/api/v1/reading-spec?${new URLSearchParams({ profile_id: agent.id, agent_variant: variant })}`
					)
					.then(async (res) => (res.ok ? ((await res.json()) as ReadingSpecInfo) : null))
					.catch(() => null)
			: siteSpec(),
		locals
			.apiFetch('/api/v1/quota')
			.then(async (res) => (res.ok ? ((await res.json()) as QuotaView) : null))
			.catch(() => null)
	]);

	return { signedIn: true, agents, agent, variant, info, quota, appOffered: await offered };
};
