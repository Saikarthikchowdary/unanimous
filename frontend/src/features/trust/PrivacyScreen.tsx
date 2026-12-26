/**
 * Privacy & data: what was hidden before text left the computer (and un-hiding where allowed),
 * alerts about unusual spend and file access, taking your data with you, and erasing it with a
 * deliberate confirmation (type the word; the button stays off until then; Esc does nothing).
 */
import { useState } from 'react';
import { useAppDispatch } from '../../app/hooks';
import { lumiApi } from '../../api/lumiApi';
import type { ApiProblem } from '../../api/problems';
import {
  useDismissAlertMutation,
  useEraseDataMutation,
  useExportDataMutation,
  useGetDataSummaryQuery,
  useGetHiddenQuery,
  useListAlertsQuery,
  useSetHiddenMutation,
} from '../../api/trustApi';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { Dialog } from '../../components/Dialog';
import { SkeletonRows } from '../../components/Panel';
import { useToast } from '../../components/toast';
import { saveFile } from '../../lib/download';
import { ListError } from '../records/ListStates';
import runs from '../runs/Runs.module.scss';
import styles from './Trust.module.scss';

const COUNT_WORDS: Record<string, string> = {
  tasks: 'tasks',
  notes: 'notes',
  events: 'events',
  memories: 'memories',
  conversations: 'conversations',
  kb_documents: 'indexed documents',
  meetings: 'meetings',
  wf_runs: 'assistant runs',
  audit_log: 'audit entries',
};

function Hidden() {
  const hidden = useGetHiddenQuery();
  const [setHidden] = useSetHiddenMutation();
  const toast = useToast();
  if (hidden.isLoading) return <SkeletonRows rows={3} label="Loading hidden details" />;
  if (hidden.isError || !hidden.data) {
    return (
      <ListError
        problem={hidden.error as ApiProblem}
        what="the hidden details"
        onRetry={() => void hidden.refetch()}
      />
    );
  }
  const conversations = hidden.data.conversations;
  return (
    <section className={runs.card} aria-label="What left your computer">
      <div className={runs.cardTop}>
        <span className={runs.cardH}>What left your computer</span>
        <Badge tone="success">Personal details hidden</Badge>
      </div>
      {!conversations.length ? (
        <p className={runs.muted}>
          Nothing personal has been sent yet. Emails, phone numbers and card or bank numbers are hidden
          automatically.
        </p>
      ) : null}
      {conversations.map((c) => (
        <div key={c.conversation_id} className={runs.column}>
          <span className={runs.muted}>Chat: {c.title || c.conversation_id}</span>
          <div className={styles.sideBySide}>
            <div className={styles.wrote}>
              <span className={runs.muted}>You wrote</span>
              <p>{c.you_wrote}</p>
            </div>
            <div className={styles.saw}>
              <span className={runs.muted}>The model saw</span>
              <p>{c.model_saw}</p>
            </div>
          </div>
          <ul className={runs.list}>
            {c.items.map((item) => (
              <li key={item.id} className={runs.listItem}>
                <div className={runs.rowLink}>
                  <span>
                    <span className={styles.mono}>{item.label}</span> = {item.value}
                    {item.unhidden ? <span className={runs.muted}> · sent as written</span> : null}
                  </span>
                  {item.may_unhide ? (
                    <Button
                      size="small"
                      variant="ghost"
                      onClick={() =>
                        void setHidden({ id: item.id, unhide: !item.unhidden }).then((r) =>
                          'error' in r
                            ? toast({ tone: 'error', text: (r.error as ApiProblem).message })
                            : undefined,
                        )
                      }
                    >
                      {item.unhidden ? `Hide ${item.label} again` : `Stop hiding ${item.label}`}
                    </Button>
                  ) : (
                    <span className={runs.muted}>always hidden</span>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </div>
      ))}
      <p className={runs.muted}>
        The same detail always gets the same label inside one chat. Hidden details are put back in the answer
        on your screen.
      </p>
    </section>
  );
}

function Alerts() {
  const alerts = useListAlertsQuery();
  const [dismiss] = useDismissAlertMutation();
  const shown = (alerts.data ?? []).filter((a) => !a.dismissed);
  return (
    <section className={runs.card} aria-label="Alerts">
      <span className={runs.cardH}>Alerts</span>
      {alerts.isLoading ? <SkeletonRows rows={2} label="Loading alerts" /> : null}
      {!alerts.isLoading && !shown.length ? <p className={runs.muted}>Nothing unusual.</p> : null}
      <ul className={runs.list}>
        {shown.map((a) => (
          <li key={a.id} className={runs.listItem}>
            <div className={runs.rowLink}>
              <span>
                <Badge tone={a.severity}>{a.kind === 'spend' ? 'Spend' : 'Files'}</Badge>{' '}
                <strong>{a.title}</strong>
                <br />
                <span className={runs.muted}>{a.detail}</span>
              </span>
              <Button size="small" variant="ghost" onClick={() => void dismiss(a.id)}>
                Seen
              </Button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

function EraseDialog({ onClose }: { onClose: () => void }) {
  const summary = useGetDataSummaryQuery();
  const [typed, setTyped] = useState('');
  const [erase, erasing] = useEraseDataMutation();
  const dispatch = useAppDispatch();
  const toast = useToast();
  const word = summary.data?.confirm_word ?? 'ERASE';
  const counts = Object.entries(summary.data?.counts ?? {})
    .filter(([k, n]) => n > 0 && COUNT_WORDS[k])
    .map(([k, n]) => `${n.toLocaleString('en')} ${COUNT_WORDS[k]}`);
  const submit = async () => {
    const result = await erase(typed);
    if ('error' in result) {
      toast({ tone: 'error', text: (result.error as ApiProblem).message });
      return;
    }
    dispatch(lumiApi.util.resetApiState());
    toast({ tone: 'success', text: 'Everything was erased from this computer.' });
    onClose();
  };
  return (
    <Dialog
      open
      title="Erase all your data?"
      onClose={onClose}
      actions={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="danger"
            icon="trash-2"
            disabled={typed !== word}
            loading={erasing.isLoading}
            onClick={() => void submit()}
          >
            Erase everything
          </Button>
        </>
      }
    >
      <p>
        This removes {counts.length ? counts.join(', ') : 'all records'}, the documents’ index, memory, logs
        and backups from this computer. It cannot be undone. Export first if you want a copy.
      </p>
      <label className={runs.form}>
        <span>
          Type <strong>{word}</strong> to confirm
        </span>
        <input
          className={runs.input}
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
          autoComplete="off"
          spellCheck={false}
          aria-label={`Type ${word} to confirm`}
        />
      </label>
      <p className={runs.muted}>
        The button stays off until the word is typed exactly. Closing this does nothing to your data.
      </p>
    </Dialog>
  );
}

export function PrivacyScreen() {
  const [exportData, exporting] = useExportDataMutation();
  const [erasing, setErasing] = useState(false);
  const toast = useToast();
  const doExport = async () => {
    const result = await exportData();
    if ('error' in result) {
      toast({ tone: 'error', text: (result.error as ApiProblem).message });
      return;
    }
    const name = `local-assistant-export-${new Date().toISOString().slice(0, 10)}.json`;
    if (saveFile(JSON.stringify(result.data, null, 1), name, 'application/json')) {
      toast({ tone: 'success', text: `Saved ${name}.` });
    } else toast({ tone: 'error', text: 'This browser cannot save the file.' });
  };
  return (
    <div className={runs.page}>
      <header className={runs.head}>
        <div>
          <h1>Privacy &amp; data</h1>
          <p className={runs.muted}>Hidden details, alerts, and your data</p>
        </div>
      </header>
      <div className={styles.grid2}>
        <Hidden />
        <Alerts />
        <section className={runs.card} aria-label="Take my data with me">
          <span className={runs.cardH}>Take my data with me</span>
          <p className={runs.muted}>Download everything stored here as one JSON file.</p>
          <div>
            <Button
              variant="secondary"
              icon="arrow-right"
              onClick={() => void doExport()}
              loading={exporting.isLoading}
            >
              Export my data
            </Button>
          </div>
        </section>
        <section className={`${runs.card} ${styles.danger}`} aria-label="Erase my data">
          <span className={runs.cardH}>Erase my data</span>
          <p className={runs.muted}>
            Removes all records, memory, indexes, logs and backups. This cannot be undone.
          </p>
          <div>
            <Button variant="danger" icon="trash-2" onClick={() => setErasing(true)}>
              Erase everything…
            </Button>
          </div>
        </section>
      </div>
      {erasing ? <EraseDialog onClose={() => setErasing(false)} /> : null}
    </div>
  );
}
