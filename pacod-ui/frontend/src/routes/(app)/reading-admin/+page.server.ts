import { error } from '@sveltejs/kit';
import type { PageServerLoad } from './$types';
import { hasRole } from '#lib/types/auth.ts';
import { AdminReadingListSchema } from '#lib/features/readings-admin/queries.ts';

export const load: PageServerLoad = async ({ locals }) => {
	if (!hasRole(locals.user, 'admin')) {
		error(403, 'Admin role required to view readings.');
	}

	const res = await locals.apiFetch('/api/v1/readings-admin?limit=100');
	if (!res.ok) {
		error(res.status, `Failed to load readings: ${res.statusText}`);
	}
	return { initial: AdminReadingListSchema.parse(await res.json()) };
};
