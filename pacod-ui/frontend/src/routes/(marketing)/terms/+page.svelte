<script lang="ts">
	// Terms of Service — the document comes from the load (+page.server.ts, $lib/server/legal.ts):
	// the site's own legal set, or the compiled one with the operator's facts.
	import LegalDocument from '$lib/legal/LegalDocument.svelte';
	import Seo from '$lib/seo/Seo.svelte';

	let { data } = $props();
	let doc = $derived(data.doc);
</script>

<Seo title={doc.title} description={doc.metaDescription} canonicalPath="/terms" localized />

<LegalDocument {doc} />
