import { error } from '@sveltejs/kit';
import type { LibraryInfo } from '#lib/features/readings/index.ts';
import type { PageServerLoad } from './$types';

/** All entries of one of the agent's libraries: names, pictures and keywords. */
export const load: PageServerLoad = async ({ params, parent, locals }) => {
	const { agent, variant } = await parent();
	if (!agent) error(403, 'You do not have access to a reading agent.');
	const q = new URLSearchParams({ profile_id: agent.id, agent_variant: variant });
	const res = await locals.apiFetch(
		`/api/v1/reading-library/${encodeURIComponent(params.library)}?${q}`
	);
	if (res.status === 404) error(404, 'No such page');
	if (!res.ok) error(res.status, 'Could not load the page');
	return { info: (await res.json()) as LibraryInfo };
};
