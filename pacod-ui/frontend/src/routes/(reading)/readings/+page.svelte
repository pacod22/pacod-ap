<script lang="ts">
	// The archive: kept readings, the credits strip, and the only place a reading
	// can be deleted. Deletion removes the photos from disk too, which is why it
	// asks first.
	import { refreshAll } from '$app/navigation';
	import { m } from '#lib/paraglide/messages.js';
	import { deleteReading, photoUrl, type Reading } from '#lib/features/readings/index.ts';
	import { useReadingApp } from '#lib/features/readings/context.ts';
	import type { PageData } from './$types';

	let { data }: { data: PageData } = $props();
	const app = useReadingApp();

	let readings = $derived(data.readings as Reading[]);
	let quota = $derived(data.quota);
	let confirming = $state<string | null>(null);
	let working = $state(false);

	// A draft is an interrupted reading: a different label, and no share or
	// audio affordances.
	function label(r: Reading): string {
		const kind = app.l(app.kind(r.kind)?.label, r.kind);
		return r.title ? `${kind} · ${r.title}` : `${kind} · ${m.reading_untitled()}`;
	}

	function when(r: Reading): string {
		return new Date(r.created_at).toLocaleDateString(app.locale, {
			day: 'numeric',
			month: 'short'
		});
	}

	async function remove(id: string) {
		working = true;
		try {
			await deleteReading(id);
			confirming = null;
			await refreshAll();
		} finally {
			working = false;
		}
	}
</script>

<svelte:head
	><title>{m.reading_archive_title()} · {app.t('brand', m.reading_brand())}</title></svelte:head
>

<main class="r-shell">
	<header class="head">
		<a class="back" href="/read">←</a>
		<div>
			<h1 class="r-display title">{m.reading_archive_title()}</h1>
			<p class="count">{m.reading_archive_count({ count: readings.length })}</p>
		</div>
	</header>

	{#if quota?.request_enabled}
		<div class="credits">
			<span class="credits-ring">{quota.request_remaining}</span>
			<div class="credits-text">
				<strong
					>{m.reading_credits_left({
						count: quota.request_remaining,
						period: quota.request_period
					})}</strong
				>
				<span>{m.reading_credits_sub()}</span>
			</div>
			<a class="unlock" href="/read">{m.reading_read_now()}</a>
		</div>
	{/if}

	{#if !readings.length}
		<p class="empty">{app.t('archive_empty', m.reading_archive_empty())}</p>
		<a class="r-btn r-btn-primary wide" href="/read">{m.reading_archive_first()}</a>
	{:else}
		<ul class="list">
			{#each readings as r (r.id)}
				<li class="row">
					<a class="row-link" href={`/readings/${r.id}`}>
						<span class="thumb">
							{#if r.photos.length}
								<img src={photoUrl(r.id, 0)} alt="" loading="lazy" />
							{/if}
						</span>
						<span class="row-text">
							<strong>{label(r)}</strong>
							<span class="meta">
								{when(r)}
								{#if r.refusal}· {m.reading_status_refused()}
								{:else if r.status !== 'ready'}· {m.reading_status_unfinished()}{/if}
								{#if r.audio_status === 'ready'}· {m.reading_status_audio()}{/if}
								{#if r.share_slug}· {m.reading_status_shared()}{/if}
							</span>
						</span>
					</a>
					{#if confirming === r.id}
						<span class="confirm">
							<button class="r-btn-quiet danger" disabled={working} onclick={() => remove(r.id)}>
								{m.reading_delete_confirm()}
							</button>
							<button class="r-btn-quiet" onclick={() => (confirming = null)}>
								{m.reading_cancel()}
							</button>
						</span>
					{:else}
						<button
							class="r-btn-quiet"
							onclick={() => (confirming = r.id)}
							aria-label={m.reading_delete()}>✕</button
						>
					{/if}
				</li>
			{/each}
		</ul>
	{/if}

	<nav class="tabs">
		<a class="tab" href="/read">{m.reading_tab_read()}</a>
		<span class="tab on">{m.reading_tab_archive()}</span>
		<a class="tab" href="/me">{m.reading_tab_me()}</a>
	</nav>
</main>

<style>
	.head {
		display: flex;
		align-items: flex-start;
		gap: 0.75rem;
		padding: 0.75rem 0 1.125rem;
	}
	.back {
		text-decoration: none;
		color: var(--r-ink);
		font-size: 1rem;
		line-height: 1.6;
	}
	.title {
		margin: 0;
		font-size: 1.5rem;
	}
	.count {
		margin: 0.25rem 0 0;
		font-size: 0.71875rem;
		color: var(--r-ink-60);
	}

	.credits {
		display: flex;
		align-items: center;
		gap: 0.75rem;
		padding: 0.875rem 1rem;
		border-radius: 18px;
		background: var(--r-accent-soft);
		border: 1.5px solid color-mix(in srgb, var(--r-accent) 35%, transparent);
	}
	/* Not `ring`: that is a Tailwind utility, whose box-shadow drew a second circle. */
	.credits-ring {
		flex: none;
		width: 2.625rem;
		height: 2.625rem;
		border-radius: 999px;
		border: 2px dashed var(--r-accent);
		display: grid;
		place-items: center;
		font: 600 0.8125rem var(--r-font-body);
		color: var(--r-accent-deep);
	}
	.credits-text {
		flex: 1;
		display: flex;
		flex-direction: column;
	}
	.credits-text strong {
		font-size: 0.75rem;
	}
	.credits-text span {
		font-size: 0.6875rem;
		color: var(--r-ink-60);
	}
	.unlock {
		padding: 0.5rem 0.875rem;
		border-radius: 999px;
		background: var(--r-accent);
		color: var(--r-on-accent);
		font: 600 0.6875rem var(--r-font-body);
		text-decoration: none;
	}

	.list {
		list-style: none;
		margin: 1.125rem 0;
		padding: 0;
	}
	.row {
		display: flex;
		align-items: center;
		gap: 0.5rem;
		padding: 0.6875rem 0;
		border-bottom: 1px solid color-mix(in srgb, var(--r-ink) 10%, transparent);
	}
	.row-link {
		flex: 1;
		display: flex;
		align-items: center;
		gap: 0.75rem;
		text-decoration: none;
		color: inherit;
		min-width: 0;
	}
	.thumb {
		flex: none;
		width: 3.375rem;
		height: 3.375rem;
		border-radius: var(--r-radius-tile);
		border: 1.5px dashed color-mix(in srgb, var(--r-ink) 30%, transparent);
		overflow: hidden;
		background: color-mix(in srgb, var(--r-dark) 4%, transparent);
	}
	.thumb img {
		width: 100%;
		height: 100%;
		object-fit: cover;
	}
	.row-text {
		display: flex;
		flex-direction: column;
		gap: 0.1875rem;
		min-width: 0;
	}
	.row-text strong {
		font-size: 0.75rem;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.meta {
		font-size: 0.625rem;
		color: var(--r-ink-45);
	}
	.confirm {
		display: flex;
		gap: 0.25rem;
	}
	.danger {
		color: var(--r-accent-deep);
		font-weight: 600;
	}

	.empty {
		margin: 2rem 0 1rem;
		text-align: center;
		font-size: 0.8125rem;
		color: var(--r-ink-60);
	}
	.wide {
		width: 100%;
	}

	.tabs {
		display: flex;
		justify-content: space-around;
		padding-top: 0.875rem;
		margin-top: 1rem;
		border-top: 1.5px solid var(--r-ink-12);
	}
	.tab {
		font: 500 0.625rem var(--r-font-body);
		color: var(--r-ink-45);
		text-decoration: none;
	}
	.tab.on {
		font-weight: 600;
		color: var(--r-accent-deep);
	}
</style>
