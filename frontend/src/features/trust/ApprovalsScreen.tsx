/** Approvals: what is waiting for you, the dry-run switch, what dry runs would have done, and history. */
import type { ApiProblem } from '../../api/problems';
import { useGetStatusQuery } from '../../api/lumiApi';
import {
  useDecideApprovalMutation,
  useListApprovalsQuery,
  useSetDryRunMutation,
  useWouldDoQuery,
} from '../../api/trustApi';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { SkeletonRows, StatePanel } from '../../components/Panel';
import { useToast } from '../../components/toast';
import { ListError } from '../records/ListStates';
import runs from '../runs/Runs.module.scss';
import { ApprovalDetails, WouldDo } from './ApprovalPopup';
import styles from './Trust.module.scss';
import { capitalise } from './words';

const DONE_WORDS = { approved: 'Approved', denied: 'Denied', expired: 'Not answered (denied)', pending: '' };

export function ApprovalsScreen() {
  const approvals = useListApprovalsQuery();
  const status = useGetStatusQuery();
  const would = useWouldDoQuery();
  const [setDryRun, switching] = useSetDryRunMutation();
  const [decide, deciding] = useDecideApprovalMutation();
  const toast = useToast();
  if (approvals.isLoading) return <SkeletonRows rows={4} label="Loading approvals" />;
  if (approvals.isError) {
    return (
      <ListError
        problem={approvals.error as ApiProblem}
        what="the approvals"
        onRetry={() => void approvals.refetch()}
      />
    );
  }
  const all = approvals.data ?? [];
  const pending = all.filter((a) => a.status === 'pending');
  const decided = all.filter((a) => a.status !== 'pending');
  const dryRun = Boolean(status.data?.dry_run);
  const answer = async (id: string, approve: boolean) => {
    const result = await decide({ id, approve });
    if ('error' in result) toast({ tone: 'error', text: (result.error as ApiProblem).message });
    else toast({ tone: approve ? 'success' : 'info', text: result.data.result });
  };
  return (
    <div className={runs.page}>
      <header className={runs.head}>
        <div>
          <h1>Approvals</h1>
          <p className={runs.muted}>Before a risky action you see exactly what will happen</p>
        </div>
      </header>
      <section className={runs.card} aria-label="Dry run">
        <label className={styles.switch}>
          <input
            type="checkbox"
            role="switch"
            checked={dryRun}
            disabled={switching.isLoading || !status.data}
            onChange={(e) => void setDryRun(e.target.checked)}
          />
          Dry run
        </label>
        <p className={runs.muted}>
          When on, assistants do nothing: they list what they would do. A purple banner shows on every screen
          while it is on.
        </p>
      </section>
      <h2>Waiting for you</h2>
      {!pending.length ? (
        <StatePanel illustration="success" title="Nothing is waiting">
          When a rule says “Ask first”, the request shows here and as a pop-up.
        </StatePanel>
      ) : (
        pending.map((a) => (
          <section key={a.id} className={runs.card} aria-label={`Request: ${a.preview}`}>
            <span className={runs.cardH}>
              {capitalise(a.assistant)} assistant wants to: {a.preview}
            </span>
            <ApprovalDetails approval={a} left={a.seconds_left} />
            <div className={runs.actions}>
              <Button
                size="small"
                variant="danger"
                onClick={() => void answer(a.id, false)}
                loading={deciding.isLoading}
              >
                Deny
              </Button>
              <Button
                size="small"
                variant="primary"
                icon="check"
                onClick={() => void answer(a.id, true)}
                loading={deciding.isLoading}
              >
                Approve this time
              </Button>
            </div>
          </section>
        ))
      )}
      {would.data?.length ? (
        <>
          <h2>What dry runs would have done</h2>
          <WouldDo lines={[...new Set(would.data.map((e) => `${e.action} · ${e.actor}`))]} />
        </>
      ) : null}
      {decided.length ? (
        <section className={runs.card} aria-label="Decided">
          <span className={runs.cardH}>Decided</span>
          <ul className={runs.list}>
            {decided.map((a) => (
              <li key={a.id} className={runs.listItem}>
                <div className={runs.rowLink}>
                  <span>
                    {a.preview} <span className={runs.muted}>· {a.result}</span>
                  </span>
                  <Badge tone={a.status === 'approved' ? 'info' : 'neutral'}>{DONE_WORDS[a.status]}</Badge>
                </div>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}
