/**
 * The approval pop-up, on every screen: what an assistant wants to do, for whom you asked, the rule
 * that asked and the risk, a countdown, and Approve this time / Deny / Preview as a dry run.
 * Closing it ("Later") leaves the request waiting on the Approvals screen; when time runs out it
 * counts as Deny and nothing is done.
 */
import { useEffect, useState } from 'react';
import type { ApiProblem } from '../../api/problems';
import type { Approval } from '../../api/types';
import { useDecideApprovalMutation, useListApprovalsQuery } from '../../api/trustApi';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { Dialog } from '../../components/Dialog';
import { useToast } from '../../components/toast';
import styles from './Trust.module.scss';
import { RISK_WORDS, capitalise, countdown } from './words';

export const APPROVAL_POLL_MS = 5_000;

export function ApprovalDetails({ approval, left }: { approval: Approval; left: number }) {
  return (
    <>
      <div className={styles.row}>
        <span>
          {capitalise(approval.assistant)} assistant
          {approval.asked_by_user ? ` · you asked: “${approval.asked_by_user}”` : ''}
        </span>
        <Badge tone={left === 0 ? 'neutral' : left < 60 ? 'error' : 'warn'}>
          {left === 0 ? 'Expired' : `Expires in ${countdown(left)}`}
        </Badge>
      </div>
      <div className={styles.why}>
        <span>
          <strong>Rule that asked:</strong> {approval.rule_text || 'no rule (asked by default)'}
        </span>
        <span>
          <strong>Risk:</strong> {RISK_WORDS[approval.action]}{' '}
          <Badge tone={approval.risk === 'low' ? 'success' : approval.risk === 'high' ? 'error' : 'warn'}>
            {capitalise(approval.risk)}
          </Badge>
        </span>
      </div>
    </>
  );
}

export function WouldDo({
  lines,
  onRun,
  onClose,
}: {
  lines: string[];
  onRun?: () => void;
  onClose?: () => void;
}) {
  return (
    <section className={styles.would} aria-label="What would be done">
      <span className={styles.wouldHead}>Dry run. Nothing was changed.</span>
      <strong>What it would do</strong>
      {lines.map((line) => (
        <div key={line} className={styles.row}>
          <span>{line}</span>
          <Badge tone="ai">Would do</Badge>
        </div>
      ))}
      {onRun || onClose ? (
        <div className={styles.row}>
          {onRun ? (
            <Button size="small" variant="primary" onClick={onRun}>
              Run it for real
            </Button>
          ) : null}
          {onClose ? (
            <Button size="small" variant="ghost" onClick={onClose}>
              Close
            </Button>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

function ApprovalDialog({ approval, onLater }: { approval: Approval; onLater: () => void }) {
  const [left, setLeft] = useState(approval.seconds_left);
  const [preview, setPreview] = useState(false);
  const [decide, deciding] = useDecideApprovalMutation();
  const toast = useToast();
  useEffect(() => {
    const timer = setInterval(() => setLeft((s) => Math.max(0, s - 1)), 1000);
    return () => clearInterval(timer);
  }, []);
  const answer = async (approve: boolean) => {
    const result = await decide({ id: approval.id, approve });
    if ('error' in result) toast({ tone: 'error', text: (result.error as ApiProblem).message });
    else toast({ tone: approve ? 'success' : 'info', text: result.data.result });
  };
  const expired = left === 0;
  return (
    <Dialog
      open
      title={`${capitalise(approval.assistant)} assistant wants to: ${approval.preview}`}
      onClose={onLater}
      actions={
        expired ? (
          <Button variant="secondary" onClick={onLater}>
            Close
          </Button>
        ) : (
          <>
            <Button variant="ghost" onClick={() => setPreview(true)} disabled={preview}>
              Preview as a dry run
            </Button>
            <Button variant="secondary" onClick={onLater}>
              Later
            </Button>
            <Button variant="danger" onClick={() => void answer(false)} loading={deciding.isLoading}>
              Deny
            </Button>
            <Button
              variant="primary"
              icon="check"
              onClick={() => void answer(true)}
              loading={deciding.isLoading}
            >
              Approve this time
            </Button>
          </>
        )
      }
    >
      <ApprovalDetails approval={approval} left={left} />
      {expired ? <p role="status">Not answered in time: this counts as Deny. Nothing was done.</p> : null}
      {preview && !expired ? (
        <WouldDo
          lines={[approval.preview]}
          onRun={() => void answer(true)}
          onClose={() => setPreview(false)}
        />
      ) : null}
    </Dialog>
  );
}

export function ApprovalPopup() {
  const pending = useListApprovalsQuery({ status: 'pending' }, { pollingInterval: APPROVAL_POLL_MS });
  const [later, setLater] = useState<string[]>([]);
  const first = (pending.data ?? []).find((a) => !later.includes(a.id));
  if (!first) return null;
  return <ApprovalDialog key={first.id} approval={first} onLater={() => setLater((l) => [...l, first.id])} />;
}
