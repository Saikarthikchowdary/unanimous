import { useState } from 'react';
import { Link } from 'react-router';
import { useGetRequestsQuery } from '../../api/llmApi';
import type { ApiProblem } from '../../api/problems';
import type { ChatAction, FailedTry, LlmTry, TurnData } from '../../api/types';
import { Badge } from '../../components/Badge';
import { Banner } from '../../components/Banner';
import { Button } from '../../components/Button';
import { Icon, type IconName } from '../../components/Icon';
import { assistantLabel } from './assistants';
import { formatUsdExact, sumUsd } from '../../lib/money';
import styles from './Chat.module.scss';

// ---------------- what a reply changed ----------------

const KIND: Record<string, { icon: IconName; noun: string; link: (id: string) => string }> = {
  task: { icon: 'list-checks', noun: 'task', link: (id) => `/tasks/${id}` },
  event: { icon: 'calendar', noun: 'event', link: (id) => `/calendar?event=${encodeURIComponent(id)}` },
  note: { icon: 'sticky-note', noun: 'note', link: (id) => `/notes/${id}` },
  memory: { icon: 'brain', noun: 'memory', link: () => '/memory' },
};

/** One card per change, with a link to the changed record (none for a deleted one). */
export function ActionCards({ actions }: { actions: ChatAction[] }) {
  return (
    <ul className={styles.actionCards} aria-label="What this reply changed">
      {actions.map((a, i) => {
        const kind = KIND[a.kind];
        const gone = a.op === 'delete';
        return (
          <li key={a.uid ?? i} className={styles.actionCard}>
            <Icon name={kind?.icon ?? 'check'} size={18} />
            <span className={styles.actionText}>
              <span className={styles.actionSummary}>
                {a.summary.charAt(0).toUpperCase() + a.summary.slice(1)}
              </span>
              {kind && a.id && !gone ? (
                <Link to={kind.link(a.id)} className={styles.actionLink}>
                  View {kind.noun}
                </Link>
              ) : null}
            </span>
            <Badge tone="success">Done</Badge>
          </li>
        );
      })}
    </ul>
  );
}

// ---------------- what it cost ----------------

export function CostLine({ data }: { data: TurnData }) {
  const [open, setOpen] = useState(false);
  const ids = data.request_ids ?? [];
  return (
    <>
      <p className={styles.meta}>
        <Badge tone="ai">{assistantLabel(data.assistant)} assistant</Badge>
        <span>
          model {data.model ?? 'unknown'}
          {data.fallback_used ? ' (fallback)' : ''}
        </span>
        <span>· {formatUsdExact(data.cost_usd ?? '0')}</span>
        {ids.length ? (
          <button type="button" className={styles.link} aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? 'Hide cost detail' : 'Show cost detail'}
          </button>
        ) : null}
      </p>
      {open ? <CostDetail ids={ids} total={data.cost_usd ?? '0'} /> : null}
    </>
  );
}

const outcome = (t: LlmTry) => {
  if (t.status === 'ok')
    return `answered${t.duration_ms !== null ? ` in ${(t.duration_ms / 1000).toFixed(1)} s` : ''}`;
  if (t.status === 'skipped') return `skipped: ${t.error ?? t.error_kind ?? ''}`;
  return `failed: ${t.error_kind ?? 'error'}${t.error ? ` (${t.error})` : ''}`;
};

/** Every model call of this reply and every try inside it, and their sum, which must equal the cost. */
function CostDetail({ ids, total }: { ids: string[]; total: string }) {
  const requests = useGetRequestsQuery(ids);
  if (requests.isLoading) return <p className={styles.muted}>Loading the cost detail…</p>;
  if (requests.isError || !requests.data) {
    return (
      <p className={styles.error} role="alert">
        Could not load the cost detail: {(requests.error as ApiProblem | undefined)?.message}
      </p>
    );
  }
  const tries = requests.data.flatMap((r) => r.tries ?? []);
  const sum = sumUsd(tries.map((t) => t.cost_usd));
  const exact = sum !== null && sumUsd([sum, `-${total}`]) === '0';
  return (
    <div className={styles.costDetail} aria-label="Cost detail">
      {requests.data.map((r, i) => (
        <div key={r.id}>
          <p className={styles.costHead}>
            Call {i + 1}: asked for {r.requested_model} ({r.model_reason}) ·{' '}
            {r.input_tokens + r.output_tokens} tokens · {formatUsdExact(r.cost_usd)}
          </p>
          <ol className={styles.tries}>
            {(r.tries ?? []).map((t) => (
              <li key={t.n} className={t.status === 'ok' ? styles.tryOk : styles.tryBad}>
                Try {t.n} · {t.model} · {outcome(t)} · {formatUsdExact(t.cost_usd)}
                <span className={styles.muted}>
                  {' '}
                  — why this model: {t.reason}
                  {t.waited_ms ? `, after waiting ${(t.waited_ms / 1000).toFixed(1)} s` : ''}
                </span>
              </li>
            ))}
          </ol>
        </div>
      ))}
      <p className={exact ? styles.costSum : styles.error} role="status">
        All tries together: {formatUsdExact(sum)}
        {exact ? ' = the cost of this reply' : ` — does not match ${formatUsdExact(total)}`}. Failed tries
        cost nothing.
      </p>
    </div>
  );
}

// ---------------- when no model could answer ----------------

export function FailedReply({
  problem,
  tried,
  actions,
  onRetry,
}: {
  problem: ApiProblem | null;
  tried: FailedTry[];
  actions: ChatAction[];
  onRetry: () => void;
}) {
  const offline = problem?.kind === 'unreachable' || problem?.kind === 'timeout';
  if (offline || problem?.code !== 'llm_unavailable') {
    return (
      <Banner
        tone="error"
        icon={offline ? 'wifi-off' : 'circle-alert'}
        role="alert"
        title={offline ? 'The backend is not reachable. Nothing was sent.' : 'Lumi could not write a reply.'}
        action={
          <Button size="small" icon="refresh-cw" onClick={onRetry}>
            Try again
          </Button>
        }
      >
        {problem?.message}
      </Banner>
    );
  }
  return (
    <Banner
      tone="error"
      icon="circle-alert"
      role="alert"
      title="None of the models could answer."
      action={
        <Button size="small" icon="refresh-cw" onClick={onRetry}>
          Send again
        </Button>
      }
    >
      {tried.length ? (
        <ul className={styles.tries} aria-label="What was tried">
          {tried.map((t) => (
            <li key={t.n}>
              {t.model}: {t.status === 'skipped' ? 'skipped' : (t.error_kind ?? 'failed')}
              {t.error ? ` (${t.error})` : ''}
            </li>
          ))}
        </ul>
      ) : (
        <p>{problem?.message}</p>
      )}
      <p>
        Failed tries are not charged. Your message is kept, so you can send it again.
        {actions.length ? ` Changes made before it failed: ${actions.map((a) => a.summary).join('; ')}.` : ''}
      </p>
    </Banner>
  );
}
