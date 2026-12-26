/**
 * Sending one file to the backend in pieces, so it can be paused, resumed and cancelled.
 *
 *   starting ─▶ sending ─▶ checking ─▶ stored
 *                 │ ▲                 └▶ rejected (the safety check said no, with the reason)
 *          pause  ▼ │ resume
 *                paused        (also after a network break: "resume" asks the backend where to go on)
 *   any ─cancel─▶ cancelled    (the backend deletes what it received)
 *
 * Each piece is at most max_chunk_bytes (the backend says how big), sent with a Content-Range header.
 * Resuming never trusts our own count: it asks the backend for next_offset first, so a piece that
 * arrived just before the break is not sent twice and none is skipped.
 * No library: fetch, Blob.slice and an AbortController.
 */
import { request, type Connection } from '../api/client';
import { isApiProblem, type ApiProblem } from '../api/problems';
import type { Upload } from '../api/types';

export type UploadPhase =
  'starting' | 'sending' | 'paused' | 'checking' | 'stored' | 'rejected' | 'cancelled';

export interface UploadView {
  key: string;
  filename: string;
  size: number;
  sent: number;
  phase: UploadPhase;
  /** why it was refused, or what went wrong (when paused by a break) */
  reason: string | null;
  upload: Upload | null;
}

export interface UploadTarget {
  workspace: string;
  folder?: string;
  action?: 'store' | 'import_calendar';
}

export interface UploadController {
  view(): UploadView;
  pause(): void;
  resume(): void;
  cancel(): Promise<void>;
}

export const POLL_MS = 1_000;

const problemText = (p: ApiProblem) => p.detail ?? p.message;

export function startUpload(
  connection: Connection,
  file: Blob & { name: string },
  target: UploadTarget,
  onChange: (view: UploadView) => void,
  key: string = `${file.name}:${file.size}:${Math.random().toString(36).slice(2)}`,
): UploadController {
  let view: UploadView = {
    key,
    filename: file.name,
    size: file.size,
    sent: 0,
    phase: 'starting',
    reason: null,
    upload: null,
  };
  let controller: AbortController | null = null;
  let running = false;
  let poll: ReturnType<typeof setTimeout> | null = null;

  const set = (changes: Partial<UploadView>) => {
    view = { ...view, ...changes };
    onChange(view);
  };

  const fromUpload = (u: Upload) => {
    const phase: UploadPhase =
      u.status === 'receiving'
        ? view.phase === 'paused'
          ? 'paused'
          : 'sending'
        : u.status === 'checking'
          ? 'checking'
          : u.status === 'stored'
            ? 'stored'
            : u.status === 'cancelled'
              ? 'cancelled'
              : 'rejected';
    set({
      upload: u,
      sent: u.received,
      phase,
      reason:
        phase === 'rejected'
          ? (u.reason ?? (u.status === 'expired' ? 'It took too long and expired.' : null))
          : view.reason,
    });
  };

  const watchCheck = () => {
    if (poll || !view.upload) return;
    poll = setTimeout(async () => {
      poll = null;
      try {
        const u = await request<Upload>(connection, { path: `/api/v2/uploads/${view.upload!.id}` });
        fromUpload(u.data);
      } catch {
        /* try again on the next tick */
      }
      if (view.phase === 'checking') watchCheck();
    }, POLL_MS);
  };

  const loop = async () => {
    if (running) return;
    running = true;
    controller = new AbortController();
    const signal = controller.signal;
    try {
      if (!view.upload) {
        const started = await request<Upload>(connection, {
          path: '/api/v2/uploads',
          method: 'POST',
          body: {
            filename: file.name,
            size: file.size,
            workspace: target.workspace,
            folder: target.folder ?? '',
            action: target.action ?? 'store',
          },
          signal,
        });
        fromUpload(started.data);
      } else {
        // Ask where to go on: our own count may be behind (or ahead of) what really arrived.
        const now = await request<Upload>(connection, { path: `/api/v2/uploads/${view.upload.id}`, signal });
        fromUpload(now.data);
      }
      while (view.upload && view.upload.status === 'receiving' && view.upload.next_offset !== null) {
        if (view.phase === 'paused') return;
        const first = view.upload.next_offset;
        const last = Math.min(file.size, first + view.upload.max_chunk_bytes) - 1;
        const bytes = await file.slice(first, last + 1).arrayBuffer(); // one piece in memory at a time
        if (signal.aborted) return;
        const piece = await request<Upload>(connection, {
          path: `/api/v2/uploads/${view.upload.id}`,
          method: 'PUT',
          raw: bytes,
          headers: { 'Content-Range': `bytes ${first}-${last}/${file.size}` },
          signal,
          timeoutMs: 60_000,
        });
        fromUpload(piece.data);
      }
      if (view.phase === 'checking') watchCheck();
    } catch (caught) {
      const p: ApiProblem = isApiProblem(caught) ? caught : { kind: 'unknown', message: 'Upload failed.' };
      if (p.kind === 'cancelled') return; // paused or cancelled by the user: already shown
      if (p.kind === 'unreachable' || p.kind === 'timeout' || p.kind === 'server') {
        set({ phase: 'paused', reason: `${p.message} Resume when the backend is back.` });
      } else {
        set({ phase: 'rejected', reason: problemText(p) });
      }
    } finally {
      running = false;
      controller = null;
      // Resumed while the paused piece was still being stopped: go on now.
      if (signal.aborted && view.phase === 'sending') void loop();
    }
  };

  void loop();

  return {
    view: () => view,
    pause() {
      if (view.phase !== 'sending' && view.phase !== 'starting') return;
      set({ phase: 'paused', reason: null });
      controller?.abort();
    },
    resume() {
      if (view.phase !== 'paused') return;
      set({ phase: 'sending', reason: null });
      void loop();
    },
    async cancel() {
      controller?.abort();
      if (poll) clearTimeout(poll);
      poll = null;
      const id = view.upload?.id;
      set({ phase: 'cancelled', reason: null });
      if (id && view.upload?.status === 'receiving') {
        await request(connection, { path: `/api/v2/uploads/${id}`, method: 'DELETE' }).catch(() => undefined);
      }
    },
  };
}
