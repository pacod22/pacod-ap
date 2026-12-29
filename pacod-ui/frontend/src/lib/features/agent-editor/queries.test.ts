import { describe, expect, it } from 'vitest';
import { EffectiveSchema } from './queries';

describe('EffectiveSchema', () => {
	it('takes a difference that names only one side', () => {
		const diff = [
			{ group: 'runtime', key: 'model', value: 'a' },
			{ group: 'runtime', key: 'top_p', base: null }
		];
		const effective = {
			variant: 'dev',
			version_id: 3,
			profile: {},
			runtime: {},
			prompts: {},
			respcache: {},
			pipeline: {},
			allowed_tools: null,
			cache_namespace: 'dev',
			diff_vs_prod: diff
		};
		expect(EffectiveSchema.parse(effective).diff_vs_prod).toEqual(diff);
	});
});
