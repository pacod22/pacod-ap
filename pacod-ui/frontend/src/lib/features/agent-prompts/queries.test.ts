import { describe, expect, it } from 'vitest';
import { PromptSchema, isReadingPrompt } from './queries';

const row = {
	key: 'reading_leaf.de',
	phase: 'Reading (DE)',
	language: 'de',
	label: 'A leaf — German',
	description: '',
	render: 'format',
	required_tokens: ['{photo_plan}', '{question_block}'],
	default_text: 'a',
	content: 'b',
	is_overridden: false,
	updated_by: null,
	updated_at: null
};

describe('PromptSchema', () => {
	it('takes a row of a reading, and one of an API that knows none', () => {
		expect(PromptSchema.parse(row)).toMatchObject({ managed: false, inherited_from: null });
		expect(PromptSchema.parse({ ...row, inherited_from: 'reading_leaf' }).inherited_from).toBe(
			'reading_leaf'
		);
	});
});

describe('isReadingPrompt', () => {
	it('tells a reading from a chat phase', () => {
		expect(isReadingPrompt(row)).toBe(true);
		expect(isReadingPrompt({ key: 'planner' })).toBe(false);
	});
});
