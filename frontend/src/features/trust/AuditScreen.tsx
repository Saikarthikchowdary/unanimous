/**
 * The audit record: every action with the rule that decided it, newest first. The list can be very
 * long, so it is windowed (VirtualList) and loads more pages as you scroll. "Verify log" asks the
 * backend to walk the hash chain and says plainly whether anything was changed or removed.
 */
import { useState } from 'react';
import { useGetStatusQuery } from '../../api/lumiApi';
import type { ApiProblem } from '../../api/problems';
import type { AuditEntry, AuditVerify } from '../../api/types';
import {
  useGetAuditQuery,
  useLazyGetAuditQuery,
  useVerifyAuditMutation,
  type AuditQuery,
} from '../../api/trustApi';
import { Badge } from '../../components/Badge';
import { Banner } from '../../components/Banner';
import { Button } from '../../components/Button';
import { SkeletonRows, StatePanel } from '../../components/Panel';
import { VirtualList } from '../../components/VirtualList';
import { ListError } from '../records/ListStates';
import runs from '../runs/Runs.module.scss';
import styles from './Trust.module.scss';
import { DECISION_WORDS } from './words';

const ROW = 40;

function daysBefore(today: string, days: number): string {
  const d = new Date(`${today}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() - days);
  return d.toISOString().slice(0, 10);
}

function VerifyResult({ result }: { result: AuditVerify }) {
  if (result.ok) {
    return (
      <Banner tone="success" icon="circle-check" title="Verified">
        {result.checked.toLocaleString('en')} entries checked. No change found.
      </Banner>
    );
  }
  const bad = result.first_bad!;
  return (
    <Banner tone="error" icon="shield-alert" title="Problem found" role="alert">
      Entry {bad.id}: {bad.problem}.
      {result.problems.length > 1 ? ` ${result.problems.length - 1} more problem(s) after it.` : ''}{' '}
      Everything after a broken entry can no longer be trusted.
    </Banner>
  );
}

export function AuditScreen() {
  const status = useGetStatusQuery();
  const [search, setSearch] = useState('');
  const [actor, setActor] = useState('');
  const [decision, setDecision] = useState('');
  const [range, setRange] = useState<'today' | 'week' | 'all'>('all');
  const [more, setMore] = useState<{ key: string; items: AuditEntry[]; next: number | null }>({
    key: '',
    items: [],
    next: null,
  });
  const [chosen, setChosen] = useState<AuditEntry | null>(null);
  const [verify, verifying] = useVerifyAuditMutation();
  const [verified, setVerified] = useState<AuditVerify | null>(null);
  const [loadMore, loading] = useLazyGetAuditQuery();
  const today = status.data?.today;
  const query: AuditQuery = {
    q: search.trim() || undefined,
    actor: actor || undefined,
    decision: decision || undefined,
    since: today && range !== 'all' ? daysBefore(today, range === 'today' ? 0 : 6) : undefined,
  };
  const key = JSON.stringify(query);
  const first = useGetAuditQuery(query);
  if (first.isLoading) return <SkeletonRows rows={6} label="Loading the audit log" />;
  if (first.isError || !first.data) {
    return (
      <ListError
        problem={first.error as ApiProblem}
        what="the audit log"
        onRetry={() => void first.refetch()}
      />
    );
  }
  const extra = more.key === key ? more.items : [];
  const items = [...first.data.items, ...extra];
  const next = more.key === key && more.items.length ? more.next : first.data.next_before_id;
  const fetchMore = async () => {
    if (!next || loading.isFetching) return;
    const page = await loadMore({ ...query, before_id: next }).unwrap();
    setMore({ key, items: [...extra, ...page.items], next: page.next_before_id });
  };
  return (
    <div className={runs.page}>
      <header className={runs.head}>
        <div>
          <h1>Audit log</h1>
          <p className={runs.muted}>Everything the assistants did, and why it was allowed</p>
        </div>
        <Button
          variant="primary"
          icon="shield-check"
          loading={verifying.isLoading}
          onClick={() => void verify().unwrap().then(setVerified)}
        >
          Verify log
        </Button>
      </header>
      {verified ? <VerifyResult result={verified} /> : null}
      <div className={styles.filters} role="search">
        <input
          className={runs.input}
          type="search"
          aria-label="Search the log"
          placeholder="Search the log…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <select
          className={runs.select}
          aria-label="Who"
          value={actor}
          onChange={(e) => setActor(e.target.value)}
        >
          <option value="">Who: all</option>
          {first.data.actors.map((a) => (
            <option key={a}>{a}</option>
          ))}
        </select>
        <select
          className={runs.select}
          aria-label="Decision"
          value={decision}
          onChange={(e) => setDecision(e.target.value)}
        >
          <option value="">Decision: all</option>
          {Object.entries(DECISION_WORDS).map(([k, [words]]) => (
            <option key={k} value={k}>
              {words}
            </option>
          ))}
        </select>
        <select
          className={runs.select}
          aria-label="When"
          value={range}
          onChange={(e) => setRange(e.target.value as typeof range)}
        >
          <option value="all">Any time</option>
          <option value="today">Today</option>
          <option value="week">Last 7 days</option>
        </select>
      </div>
      <div className={runs.layout}>
        <section className={runs.card} aria-label="Entries">
          {!items.length ? (
            <StatePanel illustration="empty-list" title="Nothing matches">
              Try fewer words or another filter.
            </StatePanel>
          ) : (
            <>
              <div className={`${styles.auditRow} ${styles.auditHead}`} aria-hidden="true">
                <span>Time</span>
                <span>Who</span>
                <span>What</span>
                <span>Decision</span>
                <span>Rule</span>
              </div>
              <VirtualList
                items={items}
                rowHeight={ROW}
                total={first.data.total}
                label="Audit entries"
                getKey={(e) => String(e.id)}
                onEndReached={() => void fetchMore()}
                renderRow={(e) => {
                  const [words, tone] = DECISION_WORDS[e.decision] ?? [e.decision, 'neutral'];
                  return (
                    <button type="button" className={styles.auditRow} onClick={() => setChosen(e)}>
                      <span className={styles.mono}>{e.at.slice(11, 19)}</span>
                      <span>{e.actor}</span>
                      <span title={e.action}>{e.action}</span>
                      <span>
                        <Badge tone={tone}>{words}</Badge>
                      </span>
                      <span>{e.rule}</span>
                    </button>
                  );
                }}
                footer={
                  <p className={runs.muted}>
                    Showing {items.length.toLocaleString('en')} of {first.data.total.toLocaleString('en')}
                    {next ? ' · the list loads more as you scroll' : ''}
                  </p>
                }
              />
            </>
          )}
        </section>
        {chosen ? (
          <aside className={runs.card} aria-label={`Entry ${chosen.id}`}>
            <div className={runs.cardTop}>
              <span className={runs.cardH}>Entry {chosen.id}</span>
              <Button size="small" variant="ghost" onClick={() => setChosen(null)}>
                Close
              </Button>
            </div>
            <dl className={runs.facts}>
              <div>
                <dt>When</dt>
                <dd>{chosen.at.slice(0, 19).replace('T', ' ')}</dd>
              </div>
              <div>
                <dt>Who</dt>
                <dd>{chosen.actor}</dd>
              </div>
              <div>
                <dt>Rule</dt>
                <dd>{chosen.rule || '—'}</dd>
              </div>
            </dl>
            <p>{chosen.action}</p>
            {chosen.target ? <p className={runs.muted}>{chosen.target}</p> : null}
            {Object.keys(chosen.details).length ? (
              <pre className={runs.code}>{JSON.stringify(chosen.details, null, 2)}</pre>
            ) : null}
          </aside>
        ) : null}
      </div>
    </div>
  );
}
