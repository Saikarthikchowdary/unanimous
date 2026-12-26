/**
 * Choosing a folder to index. Only allowed folders (Files, M3) are offered, and inside one only its
 * subfolders, as the backend lists them: the screen never builds a path of its own, so it cannot
 * point outside. The backend checks again when the folder is added.
 */
import { useState } from 'react';
import { useListFolderQuery, useListWorkspacesQuery } from '../../api/filesApi';
import { useAddSourceMutation, useIndexSourceMutation } from '../../api/knowledgeApi';
import type { ApiProblem } from '../../api/problems';
import type { KnowledgeSource } from '../../api/types';
import { Banner } from '../../components/Banner';
import { Button } from '../../components/Button';
import { Dialog } from '../../components/Dialog';
import { Icon } from '../../components/Icon';
import { useToast } from '../../components/toast';
import { sourceName } from './logic';
import styles from './Knowledge.module.scss';

export function AddFolderDialog({
  open,
  onClose,
  sources,
}: {
  open: boolean;
  onClose: () => void;
  sources: KnowledgeSource[];
}) {
  const workspaces = useListWorkspacesQuery();
  const usable = (workspaces.data ?? []).filter((w) => w.available);
  const [workspace, setWorkspace] = useState('');
  const [path, setPath] = useState('');
  const [exclude, setExclude] = useState('');
  const [problem, setProblem] = useState<string | null>(null);
  const chosen = workspace || usable[0]?.name || '';
  const folder = useListFolderQuery({ workspace: chosen, path }, { skip: !open || !chosen });
  const [addSource, adding] = useAddSourceMutation();
  const [indexSource] = useIndexSourceMutation();
  const toast = useToast();
  const parts = path ? path.split('/') : [];

  const close = () => {
    setPath('');
    setProblem(null);
    onClose();
  };

  const submit = async () => {
    setProblem(null);
    const name = sourceName(
      chosen,
      path,
      sources.map((s) => s.name),
    );
    const result = await addSource({
      name,
      workspace: chosen,
      path,
      exclude: exclude
        .split(',')
        .map((p) => p.trim())
        .filter(Boolean),
    });
    if ('error' in result) {
      setProblem((result.error as ApiProblem).message);
      return;
    }
    await indexSource({ name });
    toast({ tone: 'success', text: `Indexing ${chosen}${path ? `/${path}` : ''} started.` });
    close();
  };

  return (
    <Dialog
      open={open}
      title="Add a folder to index"
      onClose={close}
      actions={
        <>
          <Button variant="secondary" onClick={close}>
            Cancel
          </Button>
          <Button
            variant="primary"
            onClick={() => void submit()}
            loading={adding.isLoading}
            loadingText="Adding"
            disabled={!chosen}
          >
            Index this folder
          </Button>
        </>
      }
    >
      <div className={styles.picker}>
        {workspaces.isSuccess && usable.length === 0 ? (
          <Banner tone="info" title="No allowed folders yet">
            Add one in Files first. Only allowed folders can be indexed.
          </Banner>
        ) : null}
        <label>
          Allowed folder{' '}
          <select
            className={styles.select}
            value={chosen}
            onChange={(e) => {
              setWorkspace(e.target.value);
              setPath('');
            }}
          >
            {usable.map((w) => (
              <option key={w.name} value={w.name}>
                {w.name}
                {w.path ? ` (${w.path})` : ''}
              </option>
            ))}
          </select>
        </label>
        <nav className={styles.crumbs} aria-label="Folder to index">
          <button type="button" className={styles.linkBtn} onClick={() => setPath('')}>
            {chosen || '—'}
          </button>
          {parts.map((part, i) => (
            <span key={i}>
              {' / '}
              <button
                type="button"
                className={styles.linkBtn}
                onClick={() => setPath(parts.slice(0, i + 1).join('/'))}
              >
                {part}
              </button>
            </span>
          ))}
        </nav>
        <ul className={styles.subfolders} aria-label="Subfolders">
          {(folder.data ?? [])
            .filter((e) => e.type === 'folder')
            .map((e) => (
              <li key={e.path}>
                <button type="button" onClick={() => setPath(e.path)}>
                  <Icon name="folder" size={14} /> {e.name}
                </button>
              </li>
            ))}
          {folder.isSuccess && !folder.data.some((e) => e.type === 'folder') ? (
            <li className={styles.muted} style={{ padding: 'var(--space-2) var(--space-3)' }}>
              No subfolders: the whole folder shown above will be indexed.
            </li>
          ) : null}
        </ul>
        <label>
          Leave out (optional, separated by commas)
          <input
            className={styles.input}
            value={exclude}
            placeholder="accountant, *.bak"
            onChange={(e) => setExclude(e.target.value)}
          />
        </label>
        {problem ? (
          <Banner tone="error" title="This folder cannot be added" role="alert">
            {problem}
          </Banner>
        ) : null}
      </div>
    </Dialog>
  );
}
