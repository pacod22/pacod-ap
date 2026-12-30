import { error } from '@sveltejs/kit';
import type { LibraryEntryInfo } from '#lib/features/readings/index.ts';
import type { PageServerLoad } from './$types';

/** One entry of one of the agent's libraries, with its texts. */
export const load: PageServerLoad = async ({ params, parent, locals }) => {
	const { agent, variant } = await parent();
	if (!agent) error(403, 'You do not have access to a reading agent.');
	const q = new URLSearchParams({ profile_id: agent.id, agent_variant: variant });
	const path = [params.library, params.entry].map(encodeURIComponent).join('/');
	const res = await locals.apiFetch(`/api/v1/reading-library/${path}?${q}`);
	if (res.status === 404) error(404, 'No such page');
	if (!res.ok) error(res.status, 'Could not load the page');
	return { found: (await res.json()) as LibraryEntryInfo };
};
