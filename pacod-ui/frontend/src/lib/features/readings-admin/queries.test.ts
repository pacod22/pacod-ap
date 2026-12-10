import { describe, expect, it } from 'vitest';
import { scopedReadingAgent } from './queries';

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
