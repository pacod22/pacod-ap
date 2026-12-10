/**
 * Display helpers shared by the admin "App releases" page and the public
 * "get the app" page, /app (no query/store imports, so the public page does
 * not pull in the admin client).
 */

export function formatBytes(n: number): string {
	if (n >= 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
	if (n >= 1024) return `${Math.round(n / 1024)} KB`;
	return `${n} B`;
}

/** Android API level → marketing version (35 → "15"); null when unknown (show "API n"). */
const ANDROID_VERSIONS: Record<number, string> = {
	26: '8.0',
	27: '8.1',
	28: '9',
	29: '10',
	30: '11',
	31: '12',
	32: '12L',
	33: '13',
	34: '14',
	35: '15',
	36: '16',
	37: '17'
};
export function androidVersion(sdk: number | null | undefined): string | null {
	if (!sdk) return null;
	return ANDROID_VERSIONS[sdk] ?? null;
}
