import { error } from '@sveltejs/kit';
import type { PageServerLoad } from './$types';
import { hasRole } from '#lib/types/auth.ts';
import { AppReleaseListSchema } from '#lib/features/app-releases/queries.ts';

export const load: PageServerLoad = async ({ locals }) => {
	if (!hasRole(locals.user, 'admin')) {
		error(403, 'Admin role required to manage app releases.');
	}

	const res = await locals.apiFetch('/api/v1/app-releases-admin');
	if (!res.ok) {
		error(res.status, `Failed to load app releases: ${res.statusText}`);
	}
	return { initial: AppReleaseListSchema.parse(await res.json()) };
};
