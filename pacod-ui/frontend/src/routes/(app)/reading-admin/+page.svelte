<script lang="ts">
	import ManagedNotice from '#lib/components/agent-editor/ManagedNotice.svelte';
	/**
	 * Admin · Readings.
	 *
	 * What an operator needs for a reading agent: what it has produced (and what
	 * it cost), the knobs that govern it, and its reading spec (the kinds, slots,
	 * prompts, texts and look, as one JSON document). All scoped by the top-bar
	 * profile selector like every other profile-scoped admin page. The settings and
	 * the spec are one reading agent's: under "All profiles", or with another kind of
	 * agent selected, the page asks which reading agent instead (the list still shows
	 * the readings in scope).
	 *
	 * Read-and-take-down only: an admin can delete a reading or revoke its public
	 * link, but cannot edit one. Editing would put words in the reader's mouth
	 * under a user's name.
	 */
	import { m } from '#lib/paraglide/messages.js';
	import { getLocale } from '#lib/paraglide/runtime.js';
	import { selectedProfile } from '#lib/stores/selectedProfile.svelte.ts';
	import { profilesQuery, readingProfiles, shortNameFor } from '#lib/features/profiles/queries.ts';
	import {
		createReadingListQuery,
		createReadingDetailQuery,
		createReadingConfigQuery,
		createReadingLibrariesQuery,
		createReadingSpecQuery,
		replaceReadingLibraryMutation,
		replaceReadingSpecMutation,
		scopedReadingAgent,
		specProblems,
		updateReadingConfigMutation,
		deleteReadingMutation,
		overrideNames,
		unshareReadingMutation,
		type ReadingConfig,
		type SpecProblem
	} from '#lib/features/readings-admin/queries.ts';
	import { ApiError } from '#lib/api/client.ts';
	import { localized } from '#lib/features/readings/index.ts';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	let kindFilter = $state('');
	let statusFilter = $state('');
	let openId = $state<string | null>(null);
	let confirmingDelete = $state<string | null>(null);
	let saved = $state(false);

	// The query factories take a plain options object, so re-create them inside a
	// $derived: that is how every other admin page re-fetches when a filter or the
	// top-bar profile scope changes.
	const filters = $derived({
		profile_id: selectedProfile.id,
		kind: kindFilter || undefined,
		status: statusFilter || undefined,
		limit: 200
	});
	const readings = $derived(createReadingListQuery(filters));
	const detail = $derived(createReadingDetailQuery(openId));
	// The reading agent whose settings and spec this page shows (null: ask which).
	const profiles = profilesQuery();
	const readers = $derived(readingProfiles($profiles.data ?? []));
	const agent = $derived(scopedReadingAgent($profiles.data ?? [], selectedProfile.id));
	const agentId = $derived(agent?.id ?? null);
	const scopedName = $derived.by(() => {
		const p = ($profiles.data ?? []).find((pp) => pp.id === selectedProfile.id);
		return p ? shortNameFor(p, getLocale()) : (selectedProfile.id ?? '');
	});
	// A chat (or other) agent is selected: it has no readings, settings or spec here.
	const otherAgent = $derived(!!selectedProfile.id && !!$profiles.data && !agent);
	const config = $derived(createReadingConfigQuery(agentId, !!agentId));
	const saveConfig = updateReadingConfigMutation();
	const specQuery = $derived(createReadingSpecQuery(agentId, !!agentId));
	const saveSpec = replaceReadingSpecMutation();
	const removeReading = deleteReadingMutation();
	const unshare = unshareReadingMutation();

	// SSR gives the unfiltered, unscoped first page; the query takes over in the
	// browser (and is the only source once a filter or scope is applied).
	let rows = $derived($readings.data ?? data.initial);

	let form = $state<ReadingConfig | null>(null);
	$effect(() => {
		const loaded = $config.data;
		if (loaded && !form) form = { ...loaded.effective };
	});
	// ---- The reading spec: shown as JSON, replaced whole -----------------------
	let specText = $state('');
	let specSeededFor = $state<string | null>(null);
	let specError = $state('');
	let specIssues = $state<SpecProblem[]>([]);
	let specSaved = $state(false);
	const specKinds = $derived(
		(($specQuery.data?.spec?.kinds as { id: string }[] | undefined) ?? []).map((k) => k.id)
	);
	$effect(() => {
		const loaded = $specQuery.data;
		if (loaded && specSeededFor !== loaded.profile_id) {
			specText = loaded.spec ? JSON.stringify(loaded.spec, null, 2) : '';
			specSeededFor = loaded.profile_id;
		}
	});

	async function loadSpecFile(e: Event) {
		const file = (e.currentTarget as HTMLInputElement).files?.[0];
		if (file) specText = await file.text();
	}

	async function persistSpec() {
		specError = '';
		specIssues = [];
		specSaved = false;
		if (!agentId) return;
		let doc: unknown;
		try {
			doc = JSON.parse(specText);
		} catch (err) {
			specError = m.readings_spec_not_json({ error: (err as Error).message });
			return;
		}
		try {
			const out = await $saveSpec.mutateAsync({ profileId: agentId, spec: doc });
			specText = out.spec ? JSON.stringify(out.spec, null, 2) : specText;
			specSaved = true;
			setTimeout(() => (specSaved = false), 2500);
		} catch (err) {
			const refused = err instanceof ApiError ? specProblems(err.body) : null;
			specError = refused?.message || (err as Error).message || m.readings_spec_failed();
			specIssues = refused?.problems ?? [];
		}
	}

	// ---- Its libraries: a file replaces all entries of the one it names ---------
	const librariesQuery = $derived(createReadingLibrariesQuery(agentId, !!agentId));
	const saveLibrary = replaceReadingLibraryMutation();
	let libraryError = $state('');
	let libraryIssues = $state<SpecProblem[]>([]);
	let librarySaved = $state<{ id: string; entries: number; warnings: string[] } | null>(null);

	async function loadLibraryFile(e: Event) {
		const input = e.currentTarget as HTMLInputElement;
		const file = input.files?.[0];
		input.value = '';
		if (!file) return;
		libraryError = '';
		libraryIssues = [];
		librarySaved = null;
		let library: unknown;
		try {
			library = JSON.parse(await file.text());
		} catch (err) {
			libraryError = m.readings_spec_not_json({ error: (err as Error).message });
			return;
		}
		try {
			librarySaved = await $saveLibrary.mutateAsync({ profileId: agentId, library });
		} catch (err) {
			const refused = err instanceof ApiError ? specProblems(err.body) : null;
			libraryError = refused?.message || (err as Error).message || m.readings_library_failed();
			libraryIssues = refused?.problems ?? [];
		}
	}

	// A profile switch loads a different config and spec — drop the in-progress edits.
	$effect(() => {
		void selectedProfile.id; // re-run on profile switch
		form = null;
		saved = false;
		specSeededFor = null;
		specError = '';
		specIssues = [];
		libraryError = '';
		libraryIssues = [];
		librarySaved = null;
		kindFilter = '';
	});

	async function persist() {
		if (!form || !agentId) return;
		// Only the fields this card still renders. `form` is seeded once per profile
		// switch, so sending the whole object would write a stale vision/TTS model
		// back over one just set on the LLM & Search page, which now owns them.
		await $saveConfig.mutateAsync({
			profileId: agentId,
			patch: {
				max_photos: form.max_photos,
				max_upload_mb: form.max_upload_mb,
				share_enabled: form.share_enabled,
				draft_ttl_hours: form.draft_ttl_hours,
				retention_days: form.retention_days
			}
		});
		saved = true;
		setTimeout(() => (saved = false), 2500);
	}

	function money(n: number): string {
		return n ? `$${n.toFixed(4)}` : '—';
	}
	function when(iso: string): string {
		return new Date(iso).toLocaleString();
	}
</script>

<svelte:head><title>{m.readings_admin_title()}</title></svelte:head>

<div class="page">
	<header class="page-head">
		<h1>{m.readings_admin_title()}</h1>
		<p class="muted">{m.readings_admin_sub()}</p>
	</header>

	{#if agent}
		<ManagedNotice fields={$config.data?.managed_fields ?? []} />

		<!-- ============ Config ============ -->
		<section class="card">
			<h2>{m.readings_admin_config()}</h2>
			<p class="muted models-elsewhere">
				{m.readings_cfg_models_moved()}
				<a href="/llm-config">{m.nav_llm_search()}</a>.
			</p>
			{#if form}
				<div class="grid">
					<label>
						<span>{m.readings_cfg_max_photos()}</span>
						<input class="field-input" type="number" min="1" max="8" bind:value={form.max_photos} />
					</label>
					<label>
						<span>{m.readings_cfg_max_upload()}</span>
						<input
							class="field-input"
							type="number"
							min="1"
							max="50"
							bind:value={form.max_upload_mb}
						/>
					</label>
					<label>
						<span>{m.readings_cfg_draft_ttl()}</span>
						<input
							class="field-input"
							type="number"
							min="1"
							max="720"
							bind:value={form.draft_ttl_hours}
						/>
						<small>{m.readings_cfg_draft_ttl_help()}</small>
					</label>
					<label>
						<span>{m.readings_cfg_retention()}</span>
						<input
							class="field-input"
							type="number"
							min="0"
							max="3650"
							bind:value={form.retention_days}
						/>
						<small>{m.readings_cfg_retention_help()}</small>
					</label>
				</div>
				<div class="toggles">
					<label class="toggle">
						<input type="checkbox" bind:checked={form.share_enabled} />
						<span>{m.readings_cfg_share_enabled()}</span>
					</label>
				</div>
				<div class="actions">
					<button class="btn-primary" onclick={persist} disabled={$saveConfig.isPending}>
						{m.readings_cfg_save()}
					</button>
					{#if saved}<span class="ok">{m.readings_cfg_saved()}</span>{/if}
				</div>
			{:else}
				<p class="muted">{m.readings_loading()}</p>
			{/if}
		</section>

		<!-- ============ The reading spec ============ -->
		<section class="card">
			<h2>{m.readings_spec_title()}</h2>
			<p class="muted">{m.readings_spec_sub()}</p>
			{#if $specQuery.data && !$specQuery.data.spec}
				<p class="muted">{m.readings_spec_none()}</p>
			{/if}
			{#if Object.keys($specQuery.data?.prompt_overrides ?? {}).length}
				<p class="muted">
					{m.readings_spec_overrides({
						kinds: overrideNames($specQuery.data?.prompt_overrides ?? {})
					})}
					<a href="/agent-prompts">{m.nav_prompts()}</a>.
				</p>
			{/if}
			<textarea
				class="field-textarea spec-text"
				rows="18"
				spellcheck="false"
				bind:value={specText}
				aria-label={m.readings_spec_title()}></textarea>
			{#if specError}
				<div class="spec-error" role="alert">
					<p>{specError}</p>
					{#if specIssues.length > 1}
						<ul>
							{#each specIssues.slice(0, 12) as issue, i (i)}
								<li><code>{issue.where}</code> {issue.message}</li>
							{/each}
						</ul>
					{/if}
				</div>
			{/if}
			<div class="actions">
				<button
					class="btn-primary"
					onclick={persistSpec}
					disabled={$saveSpec.isPending || !specText.trim()}
				>
					{m.readings_spec_save()}
				</button>
				<label class="file">
					<input type="file" accept="application/json,.json" onchange={loadSpecFile} />
					<span>{m.readings_spec_load_file()}</span>
				</label>
				{#if specSaved}<span class="ok">{m.readings_cfg_saved()}</span>{/if}
			</div>
		</section>

		<!-- ============ Its libraries ============ -->
		<section class="card">
			<h2>{m.readings_library_title()}</h2>
			<p class="muted">{m.readings_library_sub()}</p>
			{#if $librariesQuery.data?.length}
				<ul class="libraries">
					{#each $librariesQuery.data as lib (lib.id)}
						<li>
							<code>{lib.id}</code>
							{localized(lib.label, getLocale())}
							<span class="muted">
								{m.readings_library_row({ count: lib.entries })}{lib.in_spec
									? ''
									: ` · ${m.readings_library_not_in_spec()}`}
							</span>
						</li>
					{/each}
				</ul>
			{:else if $librariesQuery.data}
				<p class="muted">{m.readings_library_none()}</p>
			{/if}
			{#if libraryError}
				<div class="spec-error" role="alert">
					<p>{libraryError}</p>
					{#if libraryIssues.length > 1}
						<ul>
							{#each libraryIssues.slice(0, 12) as issue, i (i)}
								<li><code>{issue.where}</code> {issue.message}</li>
							{/each}
						</ul>
					{/if}
				</div>
			{/if}
			<div class="actions">
				<label class="file">
					<input
						type="file"
						accept="application/json,.json"
						disabled={$saveLibrary.isPending}
						onchange={loadLibraryFile}
					/>
					<span>{m.readings_library_load()}</span>
				</label>
				{#if librarySaved}
					<span class="ok" role="status">
						{m.readings_library_saved({ id: librarySaved.id, count: librarySaved.entries })}
					</span>
				{/if}
			</div>
			{#if librarySaved?.warnings.length}
				<ul class="libraries muted">
					{#each librarySaved.warnings as warning, i (i)}<li>{warning}</li>{/each}
				</ul>
			{/if}
		</section>
	{:else}
		<!-- ============ Which reading agent ============ -->
		<section class="card">
			<h2>{m.readings_pick_title()}</h2>
			{#if !$profiles.data}
				<p class="muted">{m.readings_loading()}</p>
			{:else if !readers.length}
				<p class="muted">{m.readings_pick_none()}</p>
				<div class="pick"><a class="btn-secondary" href="/profiles">{m.nav_profiles()}</a></div>
			{:else}
				<p class="muted">
					{otherAgent ? m.readings_pick_not_reading({ name: scopedName }) : m.readings_pick_all()}
				</p>
				<div class="pick">
					{#each readers as p (p.id)}
						<button class="btn-secondary" onclick={() => selectedProfile.set(p.id)}>
							{shortNameFor(p, getLocale())}
						</button>
					{/each}
				</div>
			{/if}
		</section>
	{/if}

	<!-- ============ List ============ -->
	{#if !otherAgent}
		<section class="card">
			<div class="filters">
				{#if specKinds.length}
					<select class="field-input" bind:value={kindFilter}>
						<option value="">{m.readings_filter_all_kinds()}</option>
						{#each specKinds as k (k)}
							<option value={k}>{k}</option>
						{/each}
					</select>
				{/if}
				<select class="field-input" bind:value={statusFilter}>
					<option value="">{m.readings_filter_all_statuses()}</option>
					<option value="ready">ready</option>
					<option value="draft">draft</option>
					<option value="failed">failed</option>
				</select>
				<span class="muted count">{m.readings_count({ count: rows.length })}</span>
			</div>

			<div class="table-wrap">
				<table>
					<thead>
						<tr>
							<th>{m.readings_col_when()}</th>
							<th>{m.readings_col_kind()}</th>
							<th>{m.readings_col_title()}</th>
							<th>{m.readings_col_user()}</th>
							<th>{m.readings_col_status()}</th>
							<th>{m.readings_col_cost()}</th>
							<th></th>
						</tr>
					</thead>
					<tbody>
						{#each rows as r (r.id)}
							<tr class:open={openId === r.id}>
								<td class="mono">{when(r.created_at)}</td>
								<td>{r.kind}</td>
								<td>
									<button class="link" onclick={() => (openId = openId === r.id ? null : r.id)}>
										{r.title || m.readings_untitled()}
									</button>
									{#if r.is_shared}<span class="badge shared">{m.reading_status_shared()}</span
										>{/if}
								</td>
								<td class="mono small">{r.user_id}</td>
								<td>
									<span class="badge {r.status}">{r.status}</span>
								</td>
								<td class="mono">{money(r.cost_usd)}</td>
								<td class="row-actions">
									{#if r.is_shared}
										<button class="link" onclick={() => $unshare.mutate(r.id)}>
											{m.readings_unshare()}
										</button>
									{/if}
									{#if confirmingDelete === r.id}
										<button
											class="link danger"
											onclick={() => {
												$removeReading.mutate(r.id);
												confirmingDelete = null;
											}}
										>
											{m.readings_delete_confirm()}
										</button>
										<button class="link" onclick={() => (confirmingDelete = null)}>
											{m.reading_cancel()}
										</button>
									{:else}
										<button class="link danger" onclick={() => (confirmingDelete = r.id)}>
											{m.reading_delete()}
										</button>
									{/if}
								</td>
							</tr>
							{#if openId === r.id}
								<tr class="detail-row">
									<td colspan="7">
										{#if $detail.data}
											<div class="detail">
												{#if $detail.data.question}
													<p>
														<strong>{m.readings_detail_question()}</strong>
														{$detail.data.question}
													</p>
												{/if}
												<p class="muted mono small">
													{m.readings_detail_model()}: {$detail.data.model ?? '—'} ·
													{$detail.data.photo_count}
													{m.readings_detail_photos()}
												</p>
												{#if $detail.data.error}
													<p class="err">{$detail.data.error}</p>
												{/if}
												<pre>{JSON.stringify($detail.data.result, null, 2)}</pre>
											</div>
										{:else}
											<p class="muted">{m.readings_loading()}</p>
										{/if}
									</td>
								</tr>
							{/if}
						{:else}
							<tr><td colspan="7" class="muted empty">{m.readings_empty()}</td></tr>
						{/each}
					</tbody>
				</table>
			</div>
		</section>
	{/if}
</div>

<style>
	.pick {
		display: flex;
		flex-wrap: wrap;
		gap: 0.5rem;
		margin-top: 0.75rem;
	}
	.spec-text {
		width: 100%;
		font-family: var(--font-mono, ui-monospace, monospace);
		font-size: 0.75rem;
		line-height: 1.45;
		margin: 0.5rem 0;
	}
	.spec-error {
		color: var(--color-danger);
		font-size: 0.8125rem;
		margin-bottom: 0.5rem;
	}
	.libraries {
		margin: 0.75rem 0;
		padding-left: 1.25rem;
		font-size: 0.875rem;
	}
	.spec-error ul {
		margin: 0.25rem 0 0 1rem;
		list-style: disc;
	}
	.file input {
		display: none;
	}
	.file span {
		cursor: pointer;
		text-decoration: underline;
		font-size: 0.8125rem;
	}
	.page {
		display: flex;
		flex-direction: column;
		gap: 1.25rem;
	}
	.page-head h1 {
		margin: 0;
		font-family: var(--font-display);
		font-size: 1.5rem;
	}
	.muted {
		color: var(--color-text-muted);
		font-size: 0.8125rem;
	}
	.card {
		background: var(--color-surface-2);
		border: 1px solid var(--color-border);
		border-radius: var(--radius-lg);
		padding: 1.25rem;
	}
	.card h2 {
		margin: 0 0 1rem;
		font-size: 1rem;
	}
	/* The model knobs moved to LLM & Search; point there rather than leaving a hole. */
	.models-elsewhere {
		margin: -0.5rem 0 1rem;
	}
	.models-elsewhere a {
		color: var(--color-brand);
		text-decoration: underline;
	}
	.grid {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(15rem, 1fr));
		gap: 1rem;
	}
	.grid label,
	.toggle {
		display: flex;
		flex-direction: column;
		gap: 0.25rem;
		font-size: 0.8125rem;
	}
	.grid small {
		color: var(--color-text-faint);
		font-size: 0.6875rem;
		line-height: 1.4;
	}
	.toggles {
		display: flex;
		gap: 1.5rem;
		margin-top: 1rem;
	}
	.toggle {
		flex-direction: row;
		align-items: center;
		gap: 0.5rem;
	}
	.actions {
		display: flex;
		align-items: center;
		gap: 0.75rem;
		margin-top: 1rem;
	}
	.btn-primary {
		padding: 0.5rem 1rem;
		border: none;
		border-radius: var(--radius-sm);
		background: var(--color-brand);
		color: var(--color-brand-fg);
		font-size: 0.8125rem;
		cursor: pointer;
	}
	.btn-secondary {
		padding: 0.5rem 1rem;
		text-decoration: none;
		border: 1px solid var(--color-border);
		border-radius: var(--radius-sm);
		background: transparent;
		color: var(--color-text);
		font-size: 0.8125rem;
		cursor: pointer;
	}
	.ok {
		color: var(--color-success);
		font-size: 0.75rem;
	}
	.filters {
		display: flex;
		align-items: center;
		gap: 0.75rem;
		margin-bottom: 1rem;
	}
	.count {
		margin-left: auto;
	}
	.table-wrap {
		overflow-x: auto;
	}
	table {
		width: 100%;
		border-collapse: collapse;
		font-size: 0.8125rem;
	}
	th {
		text-align: left;
		font-weight: 600;
		font-size: 0.6875rem;
		text-transform: uppercase;
		letter-spacing: 0.05em;
		color: var(--color-text-faint);
		padding: 0.375rem 0.5rem;
		border-bottom: 1px solid var(--color-border);
	}
	td {
		padding: 0.5rem;
		border-bottom: 1px solid var(--color-border);
		vertical-align: top;
	}
	.mono {
		font-family: var(--font-mono);
	}
	.small {
		font-size: 0.6875rem;
	}
	.link {
		background: none;
		border: none;
		padding: 0;
		color: var(--color-brand);
		font-size: inherit;
		cursor: pointer;
		text-align: left;
	}
	.link.danger {
		color: var(--color-danger);
	}
	.row-actions {
		display: flex;
		gap: 0.625rem;
		white-space: nowrap;
	}
	.badge {
		display: inline-block;
		padding: 0.0625rem 0.375rem;
		border-radius: var(--radius-sm);
		font-size: 0.625rem;
		background: var(--color-surface-3);
		color: var(--color-text-muted);
	}
	.badge.ready {
		background: var(--color-success-soft);
		color: var(--color-success);
	}
	.badge.failed {
		background: var(--color-danger-soft);
		color: var(--color-danger);
	}
	.badge.shared {
		background: var(--color-warning-soft);
		color: var(--color-warning);
		margin-left: 0.375rem;
	}
	.detail-row td {
		background: var(--color-surface-3);
	}
	.detail pre {
		max-height: 22rem;
		overflow: auto;
		font-size: 0.6875rem;
		background: var(--color-surface-2);
		padding: 0.75rem;
		border-radius: var(--radius-sm);
	}
	.err {
		color: var(--color-danger);
		font-size: 0.75rem;
	}
	.empty {
		text-align: center;
		padding: 2rem;
	}
</style>
