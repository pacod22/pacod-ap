import { error } from '@sveltejs/kit';
import { env } from '$env/dynamic/private';
import type { PageServerLoad } from './$types';

/**
 * The public share page. NO authentication — possession of the slug is the whole
 * authorisation, which is why this calls the backend directly rather than
 * through `locals.apiFetch` (there may be no session to attach) and why the
 * response deliberately carries less than the owner's view.
 */
export const load: PageServerLoad = async ({ params, fetch }) => {
	const base = env.API_INTERNAL_URL ?? 'http://localhost:8000';
	const res = await fetch(`${base}/api/v1/public/readings/${params.slug}`);
	if (res.status === 404) error(404, 'This reading is not shared.');
	if (!res.ok) error(res.status, 'Could not load this reading.');
	const reading = await res.json();
	// The shared reading's agent's look, not the visitor's (the layout applies it).
	return { slug: params.slug, reading, look: reading.look ?? null };
};
