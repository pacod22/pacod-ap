/**
 * The reading app's pages (a reading agent's front end: routes/(reading)).
 *
 * `/read` is the door a new visitor sees and `/r/<slug>` (a shared reading) opens for
 * anyone; a reading (`/read/<kind>`), the archive (`/readings…`) and the account page
 * (`/me`) need an account, and so do the agent's libraries (`/library/<id>…`).
 */
export function isReadingAppPath(path: string): boolean {
	return (
		path.startsWith('/read/') ||
		path === '/readings' ||
		path.startsWith('/readings/') ||
		path.startsWith('/library/') ||
		path === '/me' ||
		path === '/me/'
	);
}

/** A reading takes its photos in the browser; nothing else needs the camera. */
export function wantsCamera(path: string): boolean {
	return path.startsWith('/read/');
}
