<script lang="ts">
	/**
	 * Admin · App releases.
	 *
	 * The Android builds of the platform's app offered on the public "get the app"
	 * page (/app), the store links that will replace them, and the name a download
	 * is saved as. GLOBAL — there is one app, so the top-bar agent selector does not
	 * apply here.
	 *
	 * Versions are never typed: the server reads package / versionCode /
	 * versionName / minSdk from the uploaded APK and refuses a versionCode that is
	 * not above every earlier upload (and, when APP_RELEASE_PACKAGE_NAME is set,
	 * another package). Uploads are chunked (see uploadApk).
	 */
	import { X } from 'lucide-svelte';
	import { m } from '#lib/paraglide/messages.js';
	import {
		createAppReleaseListQuery,
		deleteReleaseMutation,
		errorMessage,
		NOTE_LANGUAGES,
		publishReleaseMutation,
		releaseDownloadUrl,
		updateMobileAppSettingsMutation,
		updateReleaseNotesMutation,
		uploadApk,
		appReleaseKeys,
		type AppRelease,
		type MobileAppSettings,
		type NoteLanguage
	} from '#lib/features/app-releases/queries.ts';
	import { androidVersion, formatBytes } from '#lib/features/app-releases/format.ts';
	import { useQueryClient } from '@tanstack/svelte-query';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();

	const qc = useQueryClient();
	const list = createAppReleaseListQuery();
	const saveSettings = updateMobileAppSettingsMutation();
	const publish = publishReleaseMutation();
	const saveNotes = updateReleaseNotesMutation();
	const removeRelease = deleteReleaseMutation();

	const view = $derived($list.data ?? data.initial);
	const releases = $derived(view.releases);
	const newestCode = $derived(releases.reduce((max, r) => Math.max(max, r.version_code), 0));

	// Native language names — the convention for a language picker; not translated.
	const LANGUAGE_LABELS: Record<NoteLanguage, string> = {
		en: 'English',
		bg: 'Български',
		de: 'Deutsch',
		ru: 'Русский'
	};

	// ---- Store links, APK switch, file name --------------------------------
	let settings = $state<MobileAppSettings | null>(null);
	$effect(() => {
		if (!settings) settings = { ...view.settings };
	});
	let settingsSaved = $state(false);
	let settingsError = $state('');

	async function persistSettings() {
		if (!settings) return;
		settingsError = '';
		try {
			settings = await $saveSettings.mutateAsync(settings);
			settingsSaved = true;
			setTimeout(() => (settingsSaved = false), 2500);
		} catch (e) {
			settingsError = errorMessage(e);
		}
	}

	// ---- Row actions -------------------------------------------------------
	let actionError = $state('');
	let confirmingDelete = $state<number | null>(null);
	let copiedId = $state<number | null>(null);

	async function makeLive(r: AppRelease) {
		actionError = '';
		// Android never installs a lower versionCode over a higher one, so an
		// older build only reaches NEW installs. Say so before doing it.
		if (r.version_code < newestCode && !confirm(m.app_releases_publish_older_confirm())) return;
		try {
			await $publish.mutateAsync(r.id);
		} catch (e) {
			actionError = errorMessage(e);
		}
	}

	async function remove(id: number) {
		actionError = '';
		confirmingDelete = null;
		try {
			await $removeRelease.mutateAsync(id);
		} catch (e) {
			actionError = errorMessage(e);
		}
	}

	async function copySha(r: AppRelease) {
		try {
			await navigator.clipboard.writeText(r.sha256);
			copiedId = r.id;
			setTimeout(() => (copiedId = null), 2000);
		} catch {
			/* clipboard blocked — the full hash is in the tooltip */
		}
	}

	function emptyNotes(): Record<NoteLanguage, string> {
		return { en: '', bg: '', de: '', ru: '' };
	}
	function when(iso: string | null): string {
		return iso ? new Date(iso).toLocaleString() : '—';
	}
	function minAndroid(sdk: number | null): string {
		if (!sdk) return '';
		const v = androidVersion(sdk);
		return v
			? m.app_releases_requires_android({ version: v })
			: m.app_releases_api_level({ level: sdk });
	}

	// ---- Upload dialog -----------------------------------------------------
	let uploadDialog = $state<HTMLDialogElement | null>(null);
	let file = $state<File | null>(null);
	let fileInput = $state<HTMLInputElement | null>(null);
	let uploadNotes = $state<Record<NoteLanguage, string>>(emptyNotes());
	let publishNow = $state(true);
	let uploading = $state(false);
	let validating = $state(false);
	let progress = $state(0);
	let uploadError = $state('');
	let uploaded = $state<AppRelease | null>(null);
	let controller: AbortController | null = null;

	function openUpload() {
		file = null;
		if (fileInput) fileInput.value = '';
		uploadNotes = emptyNotes();
		publishNow = true;
		progress = 0;
		uploadError = '';
		uploaded = null;
		uploadDialog?.showModal();
	}

	function closeUpload() {
		controller?.abort();
		uploadDialog?.close();
	}

	async function startUpload() {
		if (!file) return;
		uploading = true;
		validating = false;
		uploadError = '';
		progress = 0;
		controller = new AbortController();
		try {
			uploaded = await uploadApk(file, {
				notes: uploadNotes,
				publish: publishNow,
				signal: controller.signal,
				onProgress: (sent, total) => {
					progress = Math.floor((sent / total) * 100);
					validating = sent >= total;
				}
			});
			await qc.invalidateQueries({ queryKey: appReleaseKeys.all });
		} catch (e) {
			uploadError = controller.signal.aborted ? '' : errorMessage(e);
		} finally {
			uploading = false;
			validating = false;
			controller = null;
		}
	}

	// ---- Notes dialog ------------------------------------------------------
	let notesDialog = $state<HTMLDialogElement | null>(null);
	let editing = $state<AppRelease | null>(null);
	let editNotes = $state<Record<NoteLanguage, string>>(emptyNotes());
	let notesError = $state('');

	function openNotes(r: AppRelease) {
		editing = r;
		editNotes = { ...emptyNotes(), ...r.notes };
		notesError = '';
		notesDialog?.showModal();
	}

	async function persistNotes() {
		if (!editing) return;
		notesError = '';
		try {
			await $saveNotes.mutateAsync({ id: editing.id, notes: editNotes });
			notesDialog?.close();
		} catch (e) {
			notesError = errorMessage(e);
		}
	}
</script>

<svelte:head><title>{m.app_releases_title()}</title></svelte:head>

<div class="page">
	<header class="page-head">
		<h1>{m.app_releases_title()}</h1>
		<p class="muted">{m.app_releases_sub()}</p>
	</header>

	<!-- ============ Download page settings ============ -->
	<section class="card">
		<h2>{m.app_releases_store_title()}</h2>
		{#if settings}
			<div class="grid">
				<label>
					<span>{m.app_releases_play_url()}</span>
					<input
						class="field-input"
						type="url"
						placeholder="https://play.google.com/store/apps/details?id={view.package_name || '…'}"
						bind:value={settings.play_store_url}
					/>
					<small>{m.app_releases_store_help()}</small>
				</label>
				<label>
					<span>{m.app_releases_appstore_url()}</span>
					<input
						class="field-input"
						type="url"
						placeholder="https://apps.apple.com/app/…"
						bind:value={settings.app_store_url}
					/>
					<small>{m.app_releases_store_help()}</small>
				</label>
			</div>
			<label class="toggle">
				<input type="checkbox" bind:checked={settings.apk_enabled} />
				<span>{m.app_releases_apk_enabled()}</span>
			</label>
			<p class="muted help">{m.app_releases_apk_enabled_help()}</p>
			<label class="field file-name">
				<span>{m.app_releases_file_name()}</span>
				<input
					class="field-input"
					type="text"
					maxlength="104"
					placeholder="app-{'{'}version{'}'}.apk"
					bind:value={settings.file_name}
				/>
				<small>{m.app_releases_file_name_help({ placeholder: '{version}' })}</small>
			</label>
			<div class="actions">
				<button class="btn-primary" onclick={persistSettings} disabled={$saveSettings.isPending}>
					{m.app_releases_save()}
				</button>
				{#if settingsSaved}<span class="ok">{m.app_releases_saved()}</span>{/if}
				{#if settingsError}<span class="err">{settingsError}</span>{/if}
			</div>
		{/if}
	</section>

	<!-- ============ Builds ============ -->
	<section class="card">
		<div class="list-head">
			<h2>{m.app_releases_list_title()}</h2>
			<button class="btn-primary" onclick={openUpload}>{m.app_releases_upload()}</button>
		</div>
		{#if actionError}<p class="err">{actionError}</p>{/if}

		<div class="table-wrap">
			<table>
				<thead>
					<tr>
						<th>{m.app_releases_col_version()}</th>
						<th>{m.app_releases_col_size()}</th>
						<th>{m.app_releases_col_sha()}</th>
						<th>{m.app_releases_col_uploaded()}</th>
						<th>{m.app_releases_col_downloads()}</th>
						<th></th>
					</tr>
				</thead>
				<tbody>
					{#each releases as r (r.id)}
						<tr class:current={r.is_current}>
							<td>
								<strong>{r.version_name}</strong>
								<span class="muted mono">({r.version_code})</span>
								{#if r.is_current}<span class="badge live">{m.app_releases_current()}</span>{/if}
								{#if r.min_sdk}<div class="muted small">{minAndroid(r.min_sdk)}</div>{/if}
								{#if Object.keys(r.notes).length}
									<div class="muted small">
										{m.app_releases_notes_langs({ langs: Object.keys(r.notes).join(', ') })}
									</div>
								{/if}
							</td>
							<td class="mono">{formatBytes(r.bytes)}</td>
							<td class="mono small">
								<span title={r.sha256}>{r.sha256.slice(0, 12)}…</span>
								<button class="link" onclick={() => copySha(r)}>
									{copiedId === r.id ? m.app_releases_copied() : m.app_releases_copy()}
								</button>
							</td>
							<td class="small">
								{when(r.created_at)}
								{#if r.uploaded_by}<div class="muted small">{r.uploaded_by}</div>{/if}
							</td>
							<td class="mono">{r.download_count}</td>
							<td>
								<div class="row-actions">
									{#if !r.is_current}
										<button class="link" onclick={() => makeLive(r)} disabled={$publish.isPending}>
											{m.app_releases_publish()}
										</button>
									{/if}
									<button class="link" onclick={() => openNotes(r)}>
										{m.app_releases_edit_notes()}
									</button>
									<a class="link" href={releaseDownloadUrl(r.id)} download>
										{m.app_releases_download()}
									</a>
									{#if !r.is_current}
										{#if confirmingDelete === r.id}
											<button class="link danger" onclick={() => remove(r.id)}>
												{m.app_releases_delete_confirm()}
											</button>
											<button class="link" onclick={() => (confirmingDelete = null)}>
												{m.app_releases_cancel()}
											</button>
										{:else}
											<button class="link danger" onclick={() => (confirmingDelete = r.id)}>
												{m.app_releases_delete()}
											</button>
										{/if}
									{/if}
								</div>
							</td>
						</tr>
					{:else}
						<tr><td colspan="6" class="muted empty">{m.app_releases_empty()}</td></tr>
					{/each}
				</tbody>
			</table>
		</div>
	</section>
</div>

<!-- ============ Upload dialog ============ -->
<dialog
	bind:this={uploadDialog}
	class="mx-auto max-h-[90dvh] w-[calc(100%-2rem)] max-w-lg overflow-y-auto rounded-2xl p-0 shadow-2xl"
	style="background: var(--color-surface); border: 1px solid var(--color-border);"
	oncancel={(e) => {
		if (uploading) e.preventDefault();
	}}
>
	<div class="dlg-head">
		<h2>{m.app_releases_dialog_title()}</h2>
		<button
			type="button"
			class="icon-btn"
			onclick={closeUpload}
			aria-label={m.common_close()}
			disabled={uploading}
		>
			<X size={16} />
		</button>
	</div>

	{#if uploaded}
		<div class="dlg-body">
			<p class="ok-line">
				{m.app_releases_uploaded({ version: uploaded.version_name, code: uploaded.version_code })}
			</p>
			<p class="muted mono small">{uploaded.package_name} · {formatBytes(uploaded.bytes)}</p>
			<p class="muted mono small sha-full">SHA-256 {uploaded.sha256}</p>
			<div class="actions">
				<button class="btn-primary" onclick={closeUpload}>{m.app_releases_done()}</button>
			</div>
		</div>
	{:else}
		<div class="dlg-body">
			<label class="field">
				<span>{m.app_releases_file()}</span>
				<input
					bind:this={fileInput}
					type="file"
					accept=".apk,application/vnd.android.package-archive"
					disabled={uploading}
					onchange={(e) => (file = (e.currentTarget as HTMLInputElement).files?.[0] ?? null)}
				/>
				<small>
					{m.app_releases_file_help({ max: view.max_mb })}
					{view.package_name
						? m.app_releases_file_package({ package: view.package_name })
						: m.app_releases_file_any_package()}
				</small>
				{#if releases.length}
					<small>{m.app_releases_file_version_hint({ code: newestCode })}</small>
				{/if}
			</label>

			<p class="warn">{m.app_releases_key_warning()}</p>

			<fieldset class="notes" disabled={uploading}>
				<legend>{m.app_releases_notes()}</legend>
				<small class="muted">{m.app_releases_notes_help()}</small>
				{#each NOTE_LANGUAGES as lang (lang)}
					<label class="field">
						<span>{LANGUAGE_LABELS[lang]}</span>
						<textarea class="field-textarea" rows="2" bind:value={uploadNotes[lang]}></textarea>
					</label>
				{/each}
			</fieldset>

			<label class="toggle">
				<input type="checkbox" bind:checked={publishNow} disabled={uploading} />
				<span>{m.app_releases_publish_now()}</span>
			</label>

			{#if uploading}
				<div
					class="bar"
					role="progressbar"
					aria-valuemin="0"
					aria-valuemax="100"
					aria-valuenow={progress}
				>
					<div class="fill" style="width: {progress}%"></div>
				</div>
				<p class="muted small">
					{validating
						? m.app_releases_validating()
						: m.app_releases_uploading({ percent: progress })}
				</p>
			{/if}
			{#if uploadError}<p class="err">{uploadError}</p>{/if}

			<div class="actions">
				{#if uploading}
					<button class="btn-secondary" onclick={() => controller?.abort()} disabled={validating}>
						{m.app_releases_cancel()}
					</button>
				{:else}
					<button class="btn-primary" onclick={startUpload} disabled={!file}>
						{m.app_releases_start_upload()}
					</button>
				{/if}
			</div>
		</div>
	{/if}
</dialog>

<!-- ============ Notes dialog ============ -->
<dialog
	bind:this={notesDialog}
	class="mx-auto max-h-[90dvh] w-[calc(100%-2rem)] max-w-lg overflow-y-auto rounded-2xl p-0 shadow-2xl"
	style="background: var(--color-surface); border: 1px solid var(--color-border);"
>
	<div class="dlg-head">
		<h2>{m.app_releases_notes_title({ version: editing?.version_name ?? '' })}</h2>
		<button
			type="button"
			class="icon-btn"
			onclick={() => notesDialog?.close()}
			aria-label={m.common_close()}
		>
			<X size={16} />
		</button>
	</div>
	<div class="dlg-body">
		<small class="muted">{m.app_releases_notes_help()}</small>
		{#each NOTE_LANGUAGES as lang (lang)}
			<label class="field">
				<span>{LANGUAGE_LABELS[lang]}</span>
				<textarea class="field-textarea" rows="3" bind:value={editNotes[lang]}></textarea>
			</label>
		{/each}
		{#if notesError}<p class="err">{notesError}</p>{/if}
		<div class="actions">
			<button class="btn-primary" onclick={persistNotes} disabled={$saveNotes.isPending}>
				{m.app_releases_notes_save()}
			</button>
		</div>
	</div>
</dialog>

<style>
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
	.list-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 1rem;
	}
	.grid {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(18rem, 1fr));
		gap: 1rem;
	}
	.grid label,
	.field {
		display: flex;
		flex-direction: column;
		gap: 0.25rem;
		font-size: 0.8125rem;
	}
	.grid small,
	.field small {
		color: var(--color-text-faint);
		font-size: 0.6875rem;
		line-height: 1.4;
	}
	.toggle {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		margin-top: 1rem;
		font-size: 0.8125rem;
	}
	.help {
		margin: 0.25rem 0 0 1.5rem;
		font-size: 0.6875rem;
	}
	.file-name {
		max-width: 24rem;
		margin-top: 1rem;
	}
	.actions {
		display: flex;
		align-items: center;
		gap: 0.75rem;
		margin-top: 1rem;
	}
	.btn-primary,
	.btn-secondary {
		padding: 0.5rem 1rem;
		border-radius: var(--radius-sm);
		font-size: 0.8125rem;
		cursor: pointer;
	}
	.btn-primary {
		border: none;
		background: var(--color-brand);
		color: var(--color-brand-fg);
	}
	.btn-secondary {
		border: 1px solid var(--color-border);
		background: transparent;
		color: var(--color-text);
	}
	.btn-primary:disabled,
	.btn-secondary:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}
	.ok {
		color: var(--color-success);
		font-size: 0.75rem;
	}
	.err {
		color: var(--color-danger);
		font-size: 0.75rem;
	}
	.table-wrap {
		overflow-x: auto;
		margin-top: 0.75rem;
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
	tr.current td {
		background: var(--color-success-soft);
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
	.link:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}
	.row-actions {
		display: flex;
		flex-wrap: wrap;
		gap: 0.625rem;
		white-space: nowrap;
	}
	.badge {
		display: inline-block;
		margin-left: 0.375rem;
		padding: 0.0625rem 0.375rem;
		border-radius: var(--radius-sm);
		font-size: 0.625rem;
	}
	.badge.live {
		background: var(--color-success-soft);
		color: var(--color-success);
		font-weight: 600;
	}
	.empty {
		text-align: center;
		padding: 2rem;
	}

	.dlg-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		padding: 1rem 1.5rem;
		border-bottom: 1px solid var(--color-border);
	}
	.dlg-head h2 {
		margin: 0;
		font-size: 1rem;
		font-weight: 600;
	}
	.icon-btn {
		padding: 0.375rem;
		border: none;
		border-radius: var(--radius-sm);
		background: none;
		color: var(--color-text-muted);
		cursor: pointer;
	}
	.icon-btn:hover:not(:disabled) {
		background: var(--color-surface-2);
		color: var(--color-text);
	}
	.dlg-body {
		display: flex;
		flex-direction: column;
		gap: 0.875rem;
		padding: 1.25rem 1.5rem 1.5rem;
	}
	.dlg-body .actions {
		justify-content: flex-end;
		margin-top: 0.25rem;
	}
	.warn {
		margin: 0;
		padding: 0.625rem 0.75rem;
		border-radius: var(--radius-sm);
		background: var(--color-warning-soft);
		color: var(--color-warning);
		font-size: 0.75rem;
		line-height: 1.45;
	}
	.notes {
		display: flex;
		flex-direction: column;
		gap: 0.5rem;
		margin: 0;
		padding: 0;
		border: none;
	}
	.notes legend {
		font-size: 0.8125rem;
		font-weight: 600;
		margin-bottom: 0.25rem;
	}
	.toggle:has(input:disabled) {
		opacity: 0.6;
	}
	.bar {
		height: 0.5rem;
		border-radius: 999px;
		background: var(--color-surface-3);
		overflow: hidden;
	}
	.fill {
		height: 100%;
		background: var(--color-brand);
		transition: width 0.2s ease;
	}
	.ok-line {
		margin: 0;
		font-weight: 600;
		color: var(--color-success);
	}
	.sha-full {
		overflow-wrap: anywhere;
		margin: 0;
	}
</style>
