import type { PageServerLoad } from './$types';

/** The archive: the visitor's readings with this agent (the quota is the layout's). */
export const load: PageServerLoad = async ({ locals, parent }) => {
	const { agent } = await parent();
	const q = new URLSearchParams({ limit: '100' });
	if (agent) q.set('profile_id', agent.id);
	const readings = await locals
		.apiFetch(`/api/v1/readings?${q}`)
		.then(async (res) => (res.ok ? await res.json() : []))
		.catch(() => []);
	return { readings };
};
