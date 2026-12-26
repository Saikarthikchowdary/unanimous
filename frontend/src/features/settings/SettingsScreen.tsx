import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router';
import { useGetSettingsQuery, useUpdateSettingsMutation } from '../../api/lumiApi';
import { displayAddress } from '../../api/address';
import { isApiProblem, type ApiProblem } from '../../api/problems';
import type { SettingItem, SettingValue } from '../../api/types';
import { useAppDispatch, useAppSelector } from '../../app/hooks';
import { themeChosen, type ThemeChoice } from '../../app/uiSlice';
import { Badge, Chip } from '../../components/Badge';
import { Banner } from '../../components/Banner';
import { Button, IconButton } from '../../components/Button';
import { Icon } from '../../components/Icon';
import { SkeletonRows, StatePanel } from '../../components/Panel';
import { useToast } from '../../components/toast';
import { timeAgo } from '../../lib/time';
import { testConnection } from '../connection/testConnection';
import { reported } from '../connection/connectionSlice';
import { fromDraft, toDraft, displayValue, type Draft } from './settingValue';
import styles from './SettingsScreen.module.scss';

const SOURCE_HELP: Record<string, string> = {
  default: 'Built-in default: nothing sets it.',
  file: 'Set in config.toml.',
  '.env': 'Set in the .env file. Change it there.',
  environment: 'Set by an environment variable. Change it there.',
  'command line': 'Set on the command line when the backend started.',
};

function ValueInput({
  item,
  draft,
  onChange,
  error,
}: {
  item: SettingItem;
  draft: Draft;
  onChange: (d: Draft) => void;
  error?: string;
}) {
  const common = {
    'aria-label': item.label,
    'aria-invalid': error ? true : undefined,
    className: `${styles.input} ${error ? styles.invalid : ''}`,
  };
  if (item.kind === 'boolean') {
    return (
      <label className={styles.switch}>
        <input
          type="checkbox"
          role="switch"
          checked={Boolean(draft)}
          aria-label={item.label}
          onChange={(event) => onChange(event.target.checked)}
        />
        <span>{draft ? 'On' : 'Off'}</span>
      </label>
    );
  }
  if (item.kind === 'choice' && item.choices) {
    return (
      <select {...common} value={String(draft)} onChange={(event) => onChange(event.target.value)}>
        {item.nullable ? <option value="">(none)</option> : null}
        {item.choices.map((choice) => (
          <option key={choice} value={choice}>
            {choice}
          </option>
        ))}
      </select>
    );
  }
  if (item.kind === 'structured') {
    return (
      <textarea
        {...common}
        rows={3}
        spellCheck={false}
        value={String(draft)}
        onChange={(e) => onChange(e.target.value)}
      />
    );
  }
  return (
    <input
      {...common}
      type={item.kind === 'integer' || item.kind === 'number' ? 'number' : 'text'}
      min={item.min}
      max={item.max}
      step={item.kind === 'number' ? 'any' : undefined}
      spellCheck={false}
      value={String(draft)}
      onChange={(event) => onChange(event.target.value)}
    />
  );
}

function Row({
  item,
  draft,
  error,
  onChange,
  onReset,
}: {
  item: SettingItem;
  draft: Draft | undefined;
  error?: string;
  onChange: (d: Draft) => void;
  onReset: () => void;
}) {
  const dirty = draft !== undefined;
  return (
    <tr className={dirty ? styles.dirtyRow : undefined}>
      <th scope="row" className={styles.nameCell}>
        <span className={styles.label}>{item.label}</span>
        <code className={styles.key}>{item.name}</code>
      </th>
      <td className={styles.valueCell}>
        {item.editable ? (
          <>
            <ValueInput item={item} draft={draft ?? toDraft(item)} onChange={onChange} error={error} />
            {error ? (
              <p className={styles.error} role="alert">
                <Icon name="circle-alert" size={14} /> {error}
              </p>
            ) : null}
          </>
        ) : (
          <span className={styles.readonly}>
            {item.locked_reason ? <Icon name="lock" size={14} label="Locked" /> : null}
            {displayValue(item)}
          </span>
        )}
        {item.locked_reason ? <p className={styles.reason}>{item.locked_reason}</p> : null}
        {item.pending_restart ? (
          <p className={styles.pending}>
            <Badge tone="warn">Restart to apply</Badge> saved as {JSON.stringify(item.saved_value)}
          </p>
        ) : null}
      </td>
      <td>
        <Chip title={SOURCE_HELP[item.source]}>{item.source}</Chip>
      </td>
      <td>
        {item.applies === 'now' ? (
          <Badge tone="success">Applies now</Badge>
        ) : (
          <Badge tone="neutral">After restart</Badge>
        )}
      </td>
      <td className={styles.resetCell}>
        {item.editable && item.source === 'file' ? (
          <IconButton icon="rotate-ccw" label={`Reset ${item.label} to its default`} onClick={onReset} />
        ) : null}
      </td>
    </tr>
  );
}

function ConnectionCard() {
  const { origin, token, connectedSince, health } = useAppSelector((state) => state.connection);
  const dispatch = useAppDispatch();
  const navigate = useNavigate();
  const [result, setResult] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const check = async () => {
    if (!origin || !token) return;
    setBusy(true);
    const answer = await testConnection(origin, token);
    setBusy(false);
    dispatch(reported(answer.ok ? { at: Date.now() } : { at: Date.now(), problem: answer.problem }));
    setResult(answer.ok ? `Connected. Backend ${answer.status.version}.` : answer.problem.message);
  };
  return (
    <section className={styles.card} aria-labelledby="conn-h">
      <h2 id="conn-h" className={styles.cardTitle}>
        Connection
      </h2>
      <dl className={styles.facts}>
        <dt>Backend</dt>
        <dd>{origin ? displayAddress(origin) : '—'}</dd>
        <dt>Connected</dt>
        <dd>{health === 'connected' && connectedSince ? timeAgo(connectedSince) : 'no'}</dd>
        <dt>Token</dt>
        <dd>kept for this session only</dd>
      </dl>
      <div className={styles.cardActions}>
        <Button size="small" icon="plug" loading={busy} loadingText="Testing…" onClick={() => void check()}>
          Test connection
        </Button>
        <Button size="small" variant="ghost" onClick={() => void navigate('/connect')}>
          Change
        </Button>
      </div>
      {result ? (
        <p className={styles.small} role="status">
          {result}
        </p>
      ) : null}
    </section>
  );
}

function AppearanceCard() {
  const theme = useAppSelector((state) => state.ui.theme);
  const dispatch = useAppDispatch();
  const choices: ThemeChoice[] = ['light', 'dark', 'system'];
  return (
    <section className={styles.card} aria-labelledby="look-h">
      <h2 id="look-h" className={styles.cardTitle}>
        Appearance
      </h2>
      <div className={styles.segment} role="radiogroup" aria-label="Theme">
        {choices.map((choice) => (
          <button
            key={choice}
            type="button"
            role="radio"
            aria-checked={theme === choice}
            className={theme === choice ? styles.segOn : undefined}
            onClick={() => dispatch(themeChosen(choice))}
          >
            {choice.charAt(0).toUpperCase() + choice.slice(1)}
          </button>
        ))}
      </div>
      <p className={styles.small}>Saved in this browser only.</p>
    </section>
  );
}

export function SettingsScreen() {
  const query = useGetSettingsQuery();
  const [save, saving] = useUpdateSettingsMutation();
  const toast = useToast();
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [conflict, setConflict] = useState(false);
  const [find, setFind] = useState('');

  const items = query.data?.settings;
  const groups = useMemo(() => {
    const needle = find.trim().toLowerCase();
    const map = new Map<string, SettingItem[]>();
    for (const item of items ?? []) {
      if (needle && !`${item.label} ${item.name}`.toLowerCase().includes(needle)) continue;
      map.set(item.group, [...(map.get(item.group) ?? []), item]);
    }
    return [...map.entries()];
  }, [items, find]);

  if (query.isLoading) return <SkeletonRows rows={6} label="Loading settings" />;
  if (!query.data) {
    const problem = query.error as ApiProblem | undefined;
    const offline = problem?.kind === 'unreachable' || problem?.kind === 'timeout';
    return (
      <StatePanel
        role="alert"
        illustration={offline ? 'offline' : 'error'}
        title={
          offline ? 'Cannot load settings while the backend is not answering' : 'Settings could not be loaded'
        }
        action={
          <Button icon="refresh-cw" onClick={() => void query.refetch()}>
            Try again
          </Button>
        }
      >
        {problem?.message ?? 'Something went wrong.'}
      </StatePanel>
    );
  }

  const byName = new Map(query.data.settings.map((item) => [item.name, item]));
  const dirtyNames = Object.keys(drafts);

  const change = (item: SettingItem, draft: Draft) => {
    setErrors(({ [item.name]: _gone, ...rest }) => rest);
    setDrafts((all) => {
      const next = { ...all };
      if (draft === toDraft(item)) delete next[item.name];
      else next[item.name] = draft;
      return next;
    });
  };

  const submit = async (changes: Record<string, SettingValue>) => {
    setConflict(false);
    try {
      const result = await save({ changes, etag: query.data?.etag ?? null }).unwrap();
      setDrafts({});
      setErrors({});
      const now = result.applied_now.length;
      const later = result.needs_restart.length;
      toast({
        tone: later ? 'warn' : 'success',
        text: [
          `Saved ${result.saved.length} setting${result.saved.length === 1 ? '' : 's'}.`,
          now ? `${now} apply now.` : '',
          later
            ? `${later} need${later === 1 ? 's' : ''} a backend restart: ${result.needs_restart.join(', ')}.`
            : '',
        ]
          .filter(Boolean)
          .join(' '),
      });
    } catch (caught) {
      const problem = isApiProblem(caught) ? caught : null;
      if (problem?.kind === 'validation' && problem.fields?.length) {
        setErrors(Object.fromEntries(problem.fields.map((f) => [f.field, f.problem])));
        toast({ tone: 'error', text: 'Nothing was saved. Fix the marked settings.' });
      } else if (problem?.kind === 'conflict' || problem?.kind === 'precondition') {
        setConflict(true);
      } else {
        toast({ tone: 'error', text: problem?.message ?? 'Nothing was saved.' });
      }
    }
  };

  const onSave = () => {
    const changes: Record<string, SettingValue> = {};
    const problems: Record<string, string> = {};
    for (const name of dirtyNames) {
      const item = byName.get(name);
      const draft = drafts[name];
      if (!item || draft === undefined) continue;
      const parsed = fromDraft(item, draft);
      if (parsed.ok) changes[name] = parsed.value;
      else problems[name] = parsed.problem;
    }
    if (Object.keys(problems).length) {
      setErrors(problems);
      return;
    }
    void submit(changes);
  };

  return (
    <div className={styles.layout}>
      <div className={styles.mainCol}>
        <p className={styles.intro}>
          These are the backend's settings, from <code>{query.data.config_file}</code>. Changes are written to
          that file; some apply at once, others when the backend restarts. Keys and tokens are never shown.
        </p>
        {query.data.file_problem ? (
          <Banner tone="warn" title="The settings file has a problem.">
            {query.data.file_problem}
          </Banner>
        ) : null}
        {conflict ? (
          <Banner
            tone="warn"
            role="alert"
            icon="triangle-alert"
            title="Changed elsewhere."
            action={
              <Button
                size="small"
                icon="refresh-cw"
                onClick={() => {
                  setConflict(false);
                  setDrafts({});
                  void query.refetch();
                }}
              >
                Reload
              </Button>
            }
          >
            The settings file changed since this screen loaded. Nothing was saved. Reload to see the new
            values, then make your change again.
          </Banner>
        ) : null}
        <div className={styles.toolbar}>
          <label className={styles.find}>
            <Icon name="search" />
            <input
              type="search"
              placeholder="Find a setting"
              aria-label="Find a setting"
              value={find}
              onChange={(event) => setFind(event.target.value)}
            />
          </label>
          <div className={styles.saveBar}>
            {dirtyNames.length ? <span className={styles.small}>{dirtyNames.length} unsaved</span> : null}
            <Button
              variant="ghost"
              disabled={!dirtyNames.length || saving.isLoading}
              onClick={() => {
                setDrafts({});
                setErrors({});
              }}
            >
              Discard
            </Button>
            <Button
              variant="primary"
              disabled={!dirtyNames.length}
              loading={saving.isLoading}
              loadingText="Saving…"
              onClick={onSave}
            >
              Save changes
            </Button>
          </div>
        </div>
        {groups.length === 0 ? (
          <StatePanel illustration="not-found" title="No setting matches">
            Try another word.
          </StatePanel>
        ) : (
          groups.map(([group, rows]) => (
            <section key={group} className={styles.group} aria-labelledby={`g-${group}`}>
              <h2 id={`g-${group}`} className={styles.groupTitle}>
                {group}
              </h2>
              <table className={styles.table}>
                <thead>
                  <tr>
                    <th scope="col">Setting</th>
                    <th scope="col">Value</th>
                    <th scope="col">Comes from</th>
                    <th scope="col">When it applies</th>
                    <th scope="col">
                      <span className="visually-hidden">Reset</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((item) => (
                    <Row
                      key={item.name}
                      item={item}
                      draft={drafts[item.name]}
                      error={errors[item.name]}
                      onChange={(draft) => change(item, draft)}
                      onReset={() => void submit({ [item.name]: null })}
                    />
                  ))}
                </tbody>
              </table>
            </section>
          ))
        )}
      </div>
      <aside className={styles.side}>
        <ConnectionCard />
        <AppearanceCard />
        <section className={styles.card} aria-labelledby="wins-h">
          <h2 id="wins-h" className={styles.cardTitle}>
            Which value wins
          </h2>
          <ol className={styles.precedence}>
            {query.data.precedence.map((source) => (
              <li key={source}>{source}</li>
            ))}
          </ol>
          <p className={styles.small}>
            The first one in this list that sets a value wins. Only values from the file can be changed here.
          </p>
        </section>
      </aside>
    </div>
  );
}
