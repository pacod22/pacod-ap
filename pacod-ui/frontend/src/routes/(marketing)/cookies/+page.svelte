<script lang="ts">
	// Cookie Policy — content comes from the load (+page.server.ts, $lib/server/legal.ts), rendered by the
	// shared <LegalDocument>. The cookie table reflects the cookies this app
	// actually sets; the "Manage preferences" button is emitted via the `manage`
	// block inside <LegalDocument>. Entity facts come from $lib/legal/company.ts.
	import LegalDocument from '$lib/legal/LegalDocument.svelte';
	import Seo from '$lib/seo/Seo.svelte';

	let { data } = $props();
	let doc = $derived(data.doc);
</script>

<Seo title={doc.title} description={doc.metaDescription} canonicalPath="/cookies" localized />

<LegalDocument {doc} />
