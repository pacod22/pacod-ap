import { error } from '@sveltejs/kit';
import type { PageServerLoad } from './$types';

/**
 * SSR the finished reading so the result screen paints complete on first frame
 * — this is the payoff of the whole flow and it should not arrive in pieces.
 */
export const load: PageServerLoad = async ({ params, locals }) => {
	const res = await locals.apiFetch(`/api/v1/readings/${params.id}`);
	if (res.status === 404) error(404, 'No such reading');
	if (!res.ok) error(res.status, 'Could not load the reading');
	return { reading: await res.json() };
};
