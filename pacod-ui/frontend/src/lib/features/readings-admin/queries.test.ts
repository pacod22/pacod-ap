import { describe, expect, it } from 'vitest';
import { scopedReadingAgent, overrideNames, specProblems } from './queries';

const profiles = [
	{ id: 'starter', ui_kind: 'chat' },
	{ id: 'leaves', ui_kind: 'reading' },
	{ id: 'stones', ui_kind: 'reading' },
	{ id: 'legacy' } // stored before ui_kind existed: a chat agent
];

describe('scopedReadingAgent', () => {
	it('is the selected agent when it is a reading agent', () => {
		expect(scopedReadingAgent(profiles, 'stones')?.id).toBe('stones');
	});

	it('is none under "All profiles", even with reading agents to choose from', () => {
		expect(scopedReadingAgent(profiles, null)).toBeNull();
	});

	it('is none when another kind of agent is selected', () => {
		expect(scopedReadingAgent(profiles, 'starter')).toBeNull();
		expect(scopedReadingAgent(profiles, 'legacy')).toBeNull();
	});

	it('is none for an agent that is not in the list (deleted, or not loaded yet)', () => {
		expect(scopedReadingAgent(profiles, 'gone')).toBeNull();
		expect(scopedReadingAgent([], 'leaves')).toBeNull();
	});
});

describe('specProblems', () => {
	const errors = [{ loc: ['entries', 3, 'image'], msg: 'Field required' }];

	it('lists each problem of a refused spec or library by its path', () => {
		for (const code of ['invalid_reading_spec', 'invalid_reading_library']) {
			expect(specProblems({ detail: { code, message: 'refused', errors } })).toEqual({
				message: 'refused',
				problems: [{ where: 'entries.3.image', message: 'Field required' }]
			});
		}
	});

	it('is none for any other answer', () => {
		expect(specProblems({ detail: { code: 'quota_exceeded', message: 'x' } })).toBeNull();
		expect(specProblems({ detail: 'Not found' })).toBeNull();
		expect(specProblems(null)).toBeNull();
	});
});

describe('overrideNames', () => {
	it('names the kind and, for a prompt of one language, the language', () => {
		expect(overrideNames({ leaf: 'x', 'stone.de': 'y', leaf_de: 'z' })).toBe(
			'leaf, stone (DE), leaf_de'
		);
		expect(overrideNames({})).toBe('');
	});
});
