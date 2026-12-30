import { error, redirect } from '@sveltejs/kit';
import type { Reading } from '#lib/features/readings/index.ts';
import type { PageServerLoad } from './$types';

/**
 * A reading needs two facts up front: which kind (one of the agent's, from its
 * spec) and which agent to bill it to (the layout's). The photos live in the
 * browser until the user commits, which is why the whole flow is ONE route with
 * steps: navigating away from a captured photo would throw it away.
 *
 * `?from=<reading id>` reads an existing reading's photos again (`rereadHref`): the
 * page then opens at the question. Its agent has to be compared, because the layout
 * falls back to another one when the visitor does not have the agent the link names.
 */
export const load: PageServerLoad = async ({ params, parent, url, locals }) => {
	const { agent, info } = await parent();
	if (!agent) error(403, 'You do not have access to a reading agent.');
	const kind = info?.spec?.kinds.find((k) => k.id === params.kind);
	if (!kind) error(404, 'No such reading');

	const id = url.searchParams.get('from');
	if (!id) return { kindId: kind.id, from: null };
	const res = await locals.apiFetch(`/api/v1/readings/${encodeURIComponent(id)}`);
	if (res.status === 404) error(404, 'No such reading');
	if (!res.ok) error(res.status, 'Could not load the reading');
	const from = (await res.json()) as Reading;
	if (from.kind !== kind.id || from.profile_id !== agent.id) error(404, 'No such reading');
	// Nothing to send, it is being read right now, or its photos were turned down: its own
	// page says so.
	if (from.status === 'processing' || !from.photos.length || from.refusal) {
		redirect(303, `/readings/${from.id}`);
	}
	return { kindId: kind.id, from };
};
