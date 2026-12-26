import { useState } from 'react';
import { useSearchParams } from 'react-router';
import {
  useAddWorkspaceMutation,
  useListFolderQuery,
  useListWorkspacesQuery,
  useLocatePathMutation,
  useRemoveWorkspaceMutation,
} from '../../api/filesApi';
import type { ApiProblem } from '../../api/problems';
import type { FileEntry, Workspace } from '../../api/types';
import { Badge } from '../../components/Badge';
import { Banner } from '../../components/Banner';
import { Button, IconButton } from '../../components/Button';
import { Dialog } from '../../components/Dialog';
import { Field, TextInput } from '../../components/Field';
import { Icon } from '../../components/Icon';
import { SkeletonRows, StatePanel } from '../../components/Panel';
import { useToast } from '../../components/toast';
import { VirtualList } from '../../components/VirtualList';
import { friendlyDay } from '../../lib/tz';
import { useTimeZone } from '../../lib/useTimeZone';
import { ListError } from '../records/ListStates';
import styles from './Files.module.scss';

export const FILE_ROW = 44;

function size(bytes: number | null): string {
  if (bytes === null) return '—';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

/** Show a path the way this computer writes it (backslashes on Windows paths). */
function joinShown(root: string, relative: string): string {
  if (!relative) return root;
  const sep = root.includes('\\') ? '\\' : '/';
  return `${root.replace(/[\\/]+$/, '')}${sep}${relative.split('/').join(sep)}`;
}

export function FilesScreen() {
  const toast = useToast();
  const [params, setParams] = useSearchParams();
  const workspaces = useListWorkspacesQuery();
  const items = workspaces.data ?? [];
  const current = items.find((w) => w.name === params.get('ws')) ?? items.find((w) => w.available) ?? null;
  const path = current && current.name === params.get('ws') ? (params.get('path') ?? '') : '';
  const [blocked, setBlocked] = useState<string | null>(null);
  const [removing, setRemoving] = useState<Workspace | null>(null);
  const [remove, removal] = useRemoveWorkspaceMutation();
  const go = (ws: string, p = '') => {
    setBlocked(null);
    setParams(p ? { ws, path: p } : { ws }, { replace: false });
  };

  const confirmRemove = async () => {
    if (!removing) return;
    const gone = removing;
    setRemoving(null);
    await remove(gone.name)
      .unwrap()
      .then(
        () =>
          toast({
            tone: 'success',
            text: `${gone.path ?? gone.name} is no longer allowed. Nothing on disk was deleted.`,
          }),
        (caught: ApiProblem) => toast({ tone: 'error', text: caught.message }),
      );
  };

  if (workspaces.isLoading) return <SkeletonRows rows={6} label="Loading your allowed folders" />;
  if (workspaces.isError && !workspaces.data) {
    return (
      <ListError
        problem={workspaces.error as ApiProblem}
        what="your allowed folders"
        onRetry={() => void workspaces.refetch()}
      />
    );
  }

  return (
    <div className={styles.layout}>
      <header className={styles.head}>
        <h1 className={styles.h}>Files</h1>
        <p className={styles.muted}>Browse only what you have allowed.</p>
      </header>
      <section className={styles.card} aria-label="Folders Lumi may use">
        <div className={styles.cardTop}>
          <h2 className={styles.cardH}>Folders Lumi may use</h2>
        </div>
        {items.length === 0 ? (
          <p className={styles.muted}>
            No folders yet. Add one below: Lumi can read and write inside it, and nowhere else.
          </p>
        ) : (
          <ul className={styles.folders}>
            {items.map((w) => (
              <li key={w.name} className={current?.name === w.name ? styles.folderOn : undefined}>
                <button
                  type="button"
                  className={styles.folderLink}
                  onClick={() => go(w.name)}
                  disabled={!w.available}
                >
                  <Icon name="folder" />
                  <span>
                    <code>{w.path ?? w.name}</code>
                    <span className={styles.muted}>
                      “{w.name}” · {w.available ? 'read and write' : 'folder missing on this computer'}
                    </span>
                  </span>
                </button>
                {!w.available ? <Badge tone="warn">Missing</Badge> : null}
                <IconButton
                  icon="trash-2"
                  label={`Stop allowing ${w.path ?? w.name}`}
                  onClick={() => setRemoving(w)}
                />
              </li>
            ))}
          </ul>
        )}
        <AddFolder onAdded={(ws) => go(ws)} />
        <p className={styles.muted}>
          Anything outside these folders is out of reach for chat, assistants, workflows and the knowledge
          base.
        </p>
      </section>
      <section className={styles.browser} aria-label="File browser">
        <OpenPath onInside={(ws, p) => go(ws, p)} onOutside={(p) => setBlocked(p)} />
        {blocked ? <OutsideBanner path={blocked} onAdded={(ws) => go(ws)} /> : null}
        {current ? (
          <Browser workspace={current} path={path} onOpen={(p) => go(current.name, p)} />
        ) : items.length ? (
          <StatePanel illustration="not-found" title="None of your folders is available">
            Their folders are missing on this computer. Plug in the drive, or remove them and add the new
            place.
          </StatePanel>
        ) : (
          <StatePanel illustration="empty-list" title="Nothing to browse yet">
            Add a folder on the left. The browser only ever shows folders you allowed.
          </StatePanel>
        )}
      </section>
      {removing ? (
        <Dialog
          open
          title="Stop allowing this folder?"
          onClose={() => setRemoving(null)}
          actions={
            <>
              <Button variant="ghost" onClick={() => setRemoving(null)}>
                Keep it
              </Button>
              <Button variant="danger" loading={removal.isLoading} onClick={() => void confirmRemove()}>
                Stop allowing
              </Button>
            </>
          }
        >
          Lumi will no longer read or write <code>{removing.path ?? removing.name}</code>. Nothing on disk is
          deleted; you can add it again at any time.
        </Dialog>
      ) : null}
    </div>
  );
}

function AddFolder({ onAdded, initial = '' }: { onAdded: (workspace: string) => void; initial?: string }) {
  const toast = useToast();
  const [open, setOpen] = useState(Boolean(initial));
  const [path, setPath] = useState(initial);
  const [name, setName] = useState('');
  const [add, adding] = useAddWorkspaceMutation();
  const known = useListWorkspacesQuery();
  const before = new Set((known.data ?? []).map((w) => w.name));
  const [error, setError] = useState<string | null>(null);
  if (!open) {
    return (
      <Button icon="plus" onClick={() => setOpen(true)}>
        Add folder
      </Button>
    );
  }
  const submit = async () => {
    setError(null);
    await add({ path: path.trim(), name: name.trim() || undefined })
      .unwrap()
      .then(
        (list) => {
          const newest = list.find((w) => !before.has(w.name));
          toast({ tone: 'success', text: `${path.trim()} is now allowed.` });
          setOpen(false);
          setPath('');
          setName('');
          if (newest) onAdded(newest.name);
        },
        (caught: ApiProblem) => setError(caught.fields?.[0]?.problem ?? caught.message),
      );
  };
  return (
    <form
      className={styles.addForm}
      onSubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      <Field
        label="Folder (full path)"
        required
        error={error ?? undefined}
        help="For example D:\Work\Alpha. It must already exist."
      >
        {({ inputId, describedBy, invalid }) => (
          <TextInput
            id={inputId}
            aria-describedby={describedBy}
            invalid={invalid}
            value={path}
            onChange={(e) => setPath(e.target.value)}
            autoFocus
          />
        )}
      </Field>
      <Field label="Short name (optional)" help="Letters, digits, - or _. Default: the folder's name.">
        {({ inputId, describedBy }) => (
          <TextInput
            id={inputId}
            aria-describedby={describedBy}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
        )}
      </Field>
      <div className={styles.row}>
        <Button variant="ghost" onClick={() => setOpen(false)}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" loading={adding.isLoading} disabled={!path.trim()}>
          Allow this folder
        </Button>
      </div>
    </form>
  );
}

function OpenPath({
  onInside,
  onOutside,
}: {
  onInside: (ws: string, path: string) => void;
  onOutside: (path: string) => void;
}) {
  const [text, setText] = useState('');
  const [locate, locating] = useLocatePathMutation();
  const [problem, setProblem] = useState<string | null>(null);
  return (
    <form
      className={styles.openPath}
      onSubmit={(e) => {
        e.preventDefault();
        const typed = text.trim();
        if (!typed) return;
        setProblem(null);
        void locate(typed)
          .unwrap()
          .then(
            (where) => (where.inside ? onInside(where.workspace, where.path) : onOutside(typed)),
            (caught: ApiProblem) => setProblem(caught.message),
          );
      }}
    >
      <TextInput
        icon="search"
        aria-label="Open a folder by its full path"
        placeholder="Open a full path, e.g. D:\Work\Alpha\Reports"
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
      <Button type="submit" loading={locating.isLoading}>
        Open
      </Button>
      {problem ? <span className={styles.error}>{problem}</span> : null}
    </form>
  );
}

function OutsideBanner({ path, onAdded }: { path: string; onAdded: (ws: string) => void }) {
  const [adding, setAdding] = useState(false);
  return (
    <>
      <Banner
        tone="warn"
        icon="shield-alert"
        role="alert"
        title="That folder is outside the folders you allowed."
        action={
          adding ? undefined : (
            <Button size="small" onClick={() => setAdding(true)}>
              Add this folder
            </Button>
          )
        }
      >
        Opening <code>{path}</code> was blocked. Add it above if you want Lumi to use it.
      </Banner>
      {adding ? <AddFolder initial={path} onAdded={onAdded} /> : null}
    </>
  );
}

function Browser({
  workspace,
  path,
  onOpen,
}: {
  workspace: Workspace;
  path: string;
  onOpen: (path: string) => void;
}) {
  const zone = useTimeZone();
  const listing = useListFolderQuery({ workspace: workspace.name, path });
  const parts = path ? path.split('/') : [];
  const root = workspace.path ?? workspace.name;
  const problem = listing.error as ApiProblem | undefined;
  return (
    <div className={styles.listCard}>
      <nav className={styles.crumbs} aria-label="Folder">
        <button type="button" className={styles.crumb} onClick={() => onOpen('')}>
          <code>{root}</code>
        </button>
        {parts.map((part, i) => (
          <span key={parts.slice(0, i + 1).join('/')} className={styles.crumbPart}>
            <Icon name="chevron-right" size={14} />
            <button
              type="button"
              className={styles.crumb}
              onClick={() => onOpen(parts.slice(0, i + 1).join('/'))}
              aria-current={i === parts.length - 1 ? 'page' : undefined}
            >
              {part}
            </button>
          </span>
        ))}
        <Badge tone="success">Allowed</Badge>
      </nav>
      {listing.isLoading ? (
        <SkeletonRows rows={5} label="Loading the folder" />
      ) : problem && !listing.data ? (
        problem.kind === 'not_found' ? (
          <StatePanel illustration="not-found" title="Not found in this folder" role="alert">
            <code>{joinShown(root, path)}</code> does not exist here, or is outside the folders you allowed.
            (Lumi gives the same answer for both, so it never says what lies outside.)
          </StatePanel>
        ) : (
          <ListError problem={problem} what="this folder" onRetry={() => void listing.refetch()} />
        )
      ) : (listing.data ?? []).length === 0 ? (
        <StatePanel illustration="empty-list" title="This folder is empty">
          Hidden files (names starting with a dot) are never shown.
        </StatePanel>
      ) : (
        <>
          <div className={styles.columns} aria-hidden="true">
            <span>Name</span>
            <span>Size</span>
            <span>Modified</span>
          </div>
          <VirtualList<FileEntry>
            items={listing.data ?? []}
            rowHeight={FILE_ROW}
            label={`Contents of ${joinShown(root, path)}`}
            getKey={(e) => e.path}
            renderRow={(e) => (
              <div className={styles.fileRow}>
                {e.type === 'folder' ? (
                  <button type="button" className={styles.fileName} onClick={() => onOpen(e.path)}>
                    <Icon name="folder" /> {e.name}
                  </button>
                ) : (
                  <span className={styles.fileName}>
                    <Icon name="file-text" /> {e.name}
                  </span>
                )}
                <span className={styles.cellMuted}>{size(e.size)}</span>
                <span className={styles.cellMuted}>{friendlyDay(e.modified_at, zone)}</span>
              </div>
            )}
          />
        </>
      )}
    </div>
  );
}
