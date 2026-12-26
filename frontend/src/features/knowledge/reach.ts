/**
 * "Nothing from outside the allowed folders may ever appear on screen" (UI M6, a hard part).
 *
 * The backend already searches only inside the allowed folders. The screens check again before
 * showing any document text or name: a source whose folder is no longer allowed (removed in Files
 * since the answer was written, or a backend mistake) is not shown, and the screen says one was held
 * back. Two independent checks; either one alone keeps the text off the screen.
 */
import type { Workspace } from '../../api/types';

export function allowedNames(workspaces: Workspace[] | undefined): Set<string> | null {
  return workspaces ? new Set(workspaces.filter((w) => w.available).map((w) => w.name)) : null;
}

/** null = the list is still loading: show nothing yet rather than something that may be outside. */
export function inReach(workspace: string, allowed: Set<string> | null): boolean {
  return allowed !== null && allowed.has(workspace);
}

export function displayPath(workspace: string, path: string): string {
  return path ? `${workspace}/${path}` : workspace;
}

export function fileName(path: string): string {
  return path.split('/').pop() || path;
}
