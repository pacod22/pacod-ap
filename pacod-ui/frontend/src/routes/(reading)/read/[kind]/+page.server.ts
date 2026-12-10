import { error } from '@sveltejs/kit';
import type { PageServerLoad } from './$types';

/**
 * A reading needs two facts up front: which kind (one of the agent's, from its
 * spec) and which agent to bill it to (the layout's). The photos live in the
 * browser until the user commits, which is why the whole flow is ONE route with
 * steps: navigating away from a captured photo would throw it away.
 */
export const load: PageServerLoad = async ({ params, parent }) => {
	const { agent, info } = await parent();
	if (!agent) error(403, 'You do not have access to a reading agent.');
	const kind = info?.spec?.kinds.find((k) => k.id === params.kind);
	if (!kind) error(404, 'No such reading');
	return { kindId: kind.id };
};
