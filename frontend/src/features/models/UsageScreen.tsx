import { Fragment, useState } from 'react';
import { useGetRequestQuery, useGetUsageQuery, useListRequestsQuery } from '../../api/llmApi';
import { useGetStatusQuery } from '../../api/lumiApi';
import type { ApiProblem } from '../../api/problems';
import type { LlmRequest, UsageReport } from '../../api/types';
import { Badge } from '../../components/Badge';
import { SkeletonRows } from '../../components/Panel';
import { formatUsdExact, sumUsd } from '../../lib/money';
import { addDays, mondayOf } from '../../lib/days';
import { fullDateTime } from '../../lib/tz';
import { useTimeZone } from '../../lib/useTimeZone';
import { ListError } from '../records/ListStates';
import { assistantLabel } from '../chat/assistants';
import styles from './Models.module.scss';

export function UsageScreen() {
  const status = useGetStatusQuery();
  const today = status.data?.today;
  if (!today) return <SkeletonRows rows={5} label="Loading usage" />;
  return <Usage today={today} />;
}

function Usage({ today }: { today: string }) {
  const day = useGetUsageQuery({ since: today, until: today, group_by: 'status' });
  const week = useGetUsageQuery({ since: mondayOf(today), until: today, group_by: 'status' });
  const month = useGetUsageQuery({ since: `${today.slice(0, 8)}01`, until: today, group_by: 'model' });
  const days = useGetUsageQuery({ since: addDays(today, -6), until: today, group_by: 'day' });
  const requests = useListRequestsQuery({ limit: 50 });

  if (day.isError && !day.data) {
    return <ListError problem={day.error as ApiProblem} what="usage" onRetry={() => void day.refetch()} />;
  }
  return (
    <div className={styles.page}>
      <header className={styles.head}>
        <div>
          <h1>Usage &amp; cost</h1>
          <p className={styles.muted}>
            Everything the models cost, down to a single try. Amounts are exact, not rounded.
          </p>
        </div>
      </header>
      <div className={styles.stats}>
        <Stat label="Today" report={day.data} />
        <Stat label="This week" report={week.data} />
        <Stat label="This month" report={month.data} />
        <div className={styles.stat}>
          <span className={styles.statLabel}>Failed tries (this month)</span>
          <span className={styles.statValue}>{month.data ? month.data.failed_attempts : '…'}</span>
          <span className={styles.muted}>
            {month.data ? `${month.data.skipped_attempts} skipped · failed tries are not charged` : ''}
          </span>
        </div>
      </div>
      <div className={styles.split}>
        <section className={styles.card} aria-labelledby="per-day-h">
          <h2 id="per-day-h" className={styles.cardH}>
            Cost per day (US$)
          </h2>
          {days.data ? (
            <DayChart today={today} report={days.data} />
          ) : (
            <SkeletonRows rows={2} label="Loading days" />
          )}
          {month.data ? <ByModel report={month.data} /> : null}
        </section>
        <section className={styles.card} aria-labelledby="messages-h">
          <h2 id="messages-h" className={styles.cardH}>
            Model calls
          </h2>
          {requests.isLoading ? <SkeletonRows rows={4} label="Loading model calls" /> : null}
          {requests.isError ? <p className={styles.why}>{(requests.error as ApiProblem).message}</p> : null}
          {requests.data ? <Requests items={requests.data} /> : null}
        </section>
      </div>
    </div>
  );
}

function Stat({ label, report }: { label: string; report: UsageReport | undefined }) {
  return (
    <div className={styles.stat}>
      <span className={styles.statLabel}>{label}</span>
      <span className={styles.statValue}>{report ? formatUsdExact(report.total_cost_usd) : '…'}</span>
      <span className={styles.muted}>
        {report ? `${report.requests} model calls · ${report.attempts} tries` : ''}
      </span>
    </div>
  );
}

/** A small line chart, drawn by hand in SVG; the same numbers are in a table for screen readers. */
function DayChart({ today, report }: { today: string; report: UsageReport }) {
  const keys = Array.from({ length: 7 }, (_, i) => addDays(today, i - 6));
  const cost = (k: string) => Number(report.groups.find((g) => g.day === k)?.cost_usd ?? '0');
  const values = keys.map(cost);
  const max = Math.max(...values, 0.000001);
  const w = 420;
  const h = 140;
  const x = (i: number) => 20 + (i * (w - 40)) / 6;
  const y = (v: number) => h - 24 - (v / max) * (h - 44);
  const label = (k: string) =>
    k === today
      ? 'Today'
      : new Intl.DateTimeFormat('en-GB', { weekday: 'short', timeZone: 'UTC' }).format(
          new Date(`${k}T12:00:00Z`),
        );
  return (
    <>
      <svg viewBox={`0 0 ${w} ${h}`} className={styles.chart} aria-hidden="true">
        <polyline
          fill="none"
          stroke="var(--primary)"
          strokeWidth="2"
          points={values.map((v, i) => `${x(i)},${y(v)}`).join(' ')}
        />
        {values.map((v, i) => (
          <g key={keys[i]}>
            <circle
              cx={x(i)}
              cy={y(v)}
              r="3.5"
              fill="var(--bg-surface)"
              stroke="var(--primary)"
              strokeWidth="2"
            />
            <text x={x(i)} y={h - 6} textAnchor="middle" fontSize="10" fill="var(--text-3)">
              {label(keys[i]!)}
            </text>
          </g>
        ))}
      </svg>
      <table className={styles.srOnly} aria-label="Cost per day">
        <tbody>
          {keys.map((k) => (
            <tr key={k}>
              <td>{k}</td>
              <td>{formatUsdExact(report.groups.find((g) => g.day === k)?.cost_usd ?? '0')}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}

/** Cost by model this month; the rows add up exactly to the month's total, and it says so. */
function ByModel({ report }: { report: UsageReport }) {
  const sum = sumUsd(report.groups.map((g) => g.cost_usd));
  const exact = sum !== null && sumUsd([sum, `-${report.total_cost_usd}`]) === '0';
  return (
    <table className={styles.table} aria-label="Cost by model this month">
      <thead>
        <tr>
          <th scope="col">Model</th>
          <th scope="col">Tries</th>
          <th scope="col">Failed</th>
          <th scope="col">Cost</th>
        </tr>
      </thead>
      <tbody>
        {report.groups.map((g) => (
          <tr key={String(g.model)}>
            <td>{String(g.model)}</td>
            <td>{g.attempts}</td>
            <td>{g.failed_attempts}</td>
            <td className={styles.num}>{formatUsdExact(g.cost_usd)}</td>
          </tr>
        ))}
      </tbody>
      <tfoot>
        <tr>
          <td colSpan={3}>
            Total {exact ? '(the rows add up exactly)' : '(rows do not add up: please report)'}
          </td>
          <td className={styles.num}>{formatUsdExact(report.total_cost_usd)}</td>
        </tr>
      </tfoot>
    </table>
  );
}

function Requests({ items }: { items: LlmRequest[] }) {
  const zone = useTimeZone();
  const [open, setOpen] = useState<string | null>(null);
  if (!items.length) return <p className={styles.muted}>No model calls yet.</p>;
  const total = sumUsd(items.map((r) => r.cost_usd));
  return (
    <table className={styles.table} aria-label="Model calls">
      <thead>
        <tr>
          <th scope="col">When</th>
          <th scope="col">Assistant</th>
          <th scope="col">Model used</th>
          <th scope="col">Cost</th>
        </tr>
      </thead>
      <tbody>
        {items.map((r) => {
          const fellBack = r.final_model !== null && r.final_model !== r.requested_model;
          return (
            <Fragment key={r.id}>
              <tr>
                <td>{fullDateTime(r.started_at, zone)}</td>
                <td>{r.assistant ? assistantLabel(r.assistant) : r.purpose}</td>
                <td>
                  <button
                    type="button"
                    className={styles.linkBtn}
                    aria-expanded={open === r.id}
                    onClick={() => setOpen(open === r.id ? null : r.id)}
                  >
                    {r.final_model ?? r.requested_model}
                  </button>{' '}
                  {fellBack ? <Badge tone="warn">fallback</Badge> : null}
                  {r.status !== 'ok' ? (
                    <Badge tone="error">{`failed: ${r.error_kind ?? 'error'}`}</Badge>
                  ) : null}
                  {r.attempts > 1 ? <span className={styles.muted}> {r.attempts} tries</span> : null}
                </td>
                <td className={styles.num}>{formatUsdExact(r.cost_usd)}</td>
              </tr>
              {open === r.id ? (
                <tr>
                  <td colSpan={4}>
                    <Tries id={r.id} />
                  </td>
                </tr>
              ) : null}
            </Fragment>
          );
        })}
      </tbody>
      <tfoot>
        <tr>
          <td colSpan={3}>Total of these {items.length} calls</td>
          <td className={styles.num}>{formatUsdExact(total)}</td>
        </tr>
      </tfoot>
    </table>
  );
}

function Tries({ id }: { id: string }) {
  const request = useGetRequestQuery(id);
  if (request.isLoading) return <span className={styles.muted}>Loading the tries…</span>;
  if (!request.data) return <span className={styles.why}>Could not load the tries.</span>;
  const r = request.data;
  const waited = (r.tries ?? []).reduce((s, t) => s + (t.duration_ms ?? 0) + (t.waited_ms ?? 0), 0);
  return (
    <div className={styles.tries}>
      <ol>
        {(r.tries ?? []).map((t) => (
          <li key={t.n} className={t.status === 'ok' ? styles.ok : styles.bad}>
            Try {t.n}: {t.model} — {t.status === 'ok' ? 'answered' : `${t.status}: ${t.error_kind ?? ''}`}
            {t.error && t.status !== 'ok' ? ` (${t.error})` : ''} · {t.input_tokens + t.output_tokens} tokens
            · {formatUsdExact(t.cost_usd)} <span className={styles.muted}>— {t.reason}</span>
          </li>
        ))}
      </ol>
      <p className={styles.muted}>
        Asked for {r.requested_model} because: {r.model_reason}. Total time with waits:{' '}
        {(waited / 1000).toFixed(1)} s.
      </p>
    </div>
  );
}
