import { describe, expect, it } from 'vitest';
import { isAdminApiPath } from './admin-paths';

// The proxy routes by plain prefix, so an admin prefix that is also the start of
// an end-user path silently sends users to the admin container (and vice versa).
describe('isAdminApiPath — prefix traps', () => {
	it('routes each near-miss loop resource to admin-api', () => {
		expect(isAdminApiPath('/api/v1/loop-runs/12')).toBe(true);
		expect(isAdminApiPath('/api/v1/loop-run-requests')).toBe(true);
		expect(isAdminApiPath('/api/v1/loop-clusters?status=open')).toBe(true);
	});

	it('keeps the public newsletter routes on the chat api', () => {
		expect(isAdminApiPath('/api/v1/newsletter/subscribe')).toBe(false);
		expect(isAdminApiPath('/api/v1/newsletter-sources')).toBe(true);
	});

	it('routes the reference-facts resource (and its sub-paths) to admin-api', () => {
		expect(isAdminApiPath('/api/v1/reference-facts?profile_id=starter')).toBe(true);
		expect(isAdminApiPath('/api/v1/reference-facts/import')).toBe(true);
		expect(isAdminApiPath('/api/v1/tax-rates')).toBe(false);
	});

	it('routes the LLM config + gateway model list to admin-api', () => {
		expect(isAdminApiPath('/api/v1/llm-config/keys')).toBe(true);
		expect(isAdminApiPath('/api/v1/llm-models')).toBe(true);
	});

	it('routes the broker page, its search and its connection to admin-api', () => {
		expect(isAdminApiPath('/api/v1/broker')).toBe(true);
		expect(isAdminApiPath('/api/v1/broker/search?q=gpu')).toBe(true);
		expect(isAdminApiPath('/api/v1/broker/config')).toBe(true);
		expect(isAdminApiPath('/api/v1/broker/config/test')).toBe(true);
	});

	it("routes the profiles' gateway agents to admin-api", () => {
		expect(isAdminApiPath('/api/v1/gateway/agents')).toBe(true);
	});

	it("keeps a reading agent's library with its readers, and its upload with the admin", () => {
		expect(isAdminApiPath('/api/v1/reading-library/stones')).toBe(false);
		expect(isAdminApiPath('/api/v1/reading-library/stones/flat-1')).toBe(false);
		expect(isAdminApiPath('/api/v1/reading-config/library?profile_id=garden')).toBe(true);
		expect(isAdminApiPath('/api/v1/reading-config/libraries')).toBe(true);
	});

	it('keeps chat routes on the chat api', () => {
		expect(isAdminApiPath('/api/v1/chat')).toBe(false);
		expect(isAdminApiPath('/api/v1/my-profiles')).toBe(false);
	});

	it('keeps the end-user readings routes on the chat api', () => {
		expect(isAdminApiPath('/api/v1/readings')).toBe(false);
		expect(isAdminApiPath('/api/v1/readings/r1/interpret')).toBe(false);
		expect(isAdminApiPath('/api/v1/reading-spec?profile_id=x')).toBe(false);
		expect(isAdminApiPath('/api/v1/public/readings/slug')).toBe(false);
		expect(isAdminApiPath('/api/v1/readings-admin/r1')).toBe(true);
		expect(isAdminApiPath('/api/v1/reading-config/spec')).toBe(true);
	});

	it('keeps the app download on the chat api and its admin on admin-api', () => {
		expect(isAdminApiPath('/api/v1/app-releases/3/apk')).toBe(false);
		expect(isAdminApiPath('/api/v1/public/app-releases/current')).toBe(false);
		expect(isAdminApiPath('/api/v1/app-releases-admin')).toBe(true);
		expect(isAdminApiPath('/api/v1/app-releases-admin/uploads/abc?offset=0')).toBe(true);
	});
});
