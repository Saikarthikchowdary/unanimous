/**
 * Rules: who may do what, where, and how much they may spend. A wrong rule is explained at the field
 * (the backend checks it), and a sample action tests it before it is saved.
 */
import { useState } from 'react';
import type { ApiProblem } from '../../api/problems';
import type { RuleAction, RuleDecision, RuleTestResult, TrustRule, TrustRules } from '../../api/types';
import {
  useCheckRuleMutation,
  useGetRulesQuery,
  useSaveRulesMutation,
  useTestRuleMutation,
} from '../../api/trustApi';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { SkeletonRows } from '../../components/Panel';
import { useToast } from '../../components/toast';
import { ListError } from '../records/ListStates';
import runs from '../runs/Runs.module.scss';
import styles from './Trust.module.scss';
import { RULE_DECISION, whoLabel } from './words';

const NEW_RULE: TrustRule = {
  id: '',
  who: '*',
  action: 'write',
  where: '*',
  decision: 'ask',
  limit_usd: null,
};

function RuleEditor({ rules, draft, onDone }: { rules: TrustRules; draft: TrustRule; onDone: () => void }) {
  const [rule, setRule] = useState<TrustRule>(draft);
  const [problems, setProblems] = useState<Record<string, string>>({});
  const [sample, setSample] = useState({
    assistant: 'calendar',
    target: draft.where === '*' ? 'tasks' : draft.where,
  });
  const [result, setResult] = useState<RuleTestResult | null>(null);
  const [check] = useCheckRuleMutation();
  const [test, testing] = useTestRuleMutation();
  const [save, saving] = useSaveRulesMutation();
  const toast = useToast();
  const change = (values: Partial<TrustRule>) => {
    const next = { ...rule, ...values };
    if (values.action === 'spend')
      Object.assign(next, { where: 'models', limit_usd: next.limit_usd ?? '2.00' });
    setRule(next);
    setResult(null);
  };
  const validate = async (): Promise<boolean> => {
    const answer = await check(rule);
    if ('error' in answer) return false;
    setProblems(answer.data.problems);
    return answer.data.ok;
  };
  const runTest = async () => {
    if (!(await validate())) return;
    const answer = await test({ rule, sample: { ...sample, action: rule.action } });
    if ('error' in answer) toast({ tone: 'error', text: (answer.error as ApiProblem).message });
    else setResult(answer.data);
  };
  const submit = async () => {
    if (!(await validate())) return;
    const others = rules.rules.filter((r) => r.id !== rule.id);
    const list = rule.id ? rules.rules.map((r) => (r.id === rule.id ? rule : r)) : [...others, rule];
    const answer = await save({ rules: list, version: rules.version });
    if ('error' in answer) {
      const problem = answer.error as ApiProblem;
      toast({
        tone: 'error',
        text: problem.status === 412 ? 'The rules changed meanwhile. Reloaded: try again.' : problem.message,
      });
      return;
    }
    toast({ tone: 'success', text: 'Rule saved.' });
    onDone();
  };
  const remove = async () => {
    const answer = await save({ rules: rules.rules.filter((r) => r.id !== rule.id), version: rules.version });
    if ('error' in answer) toast({ tone: 'error', text: (answer.error as ApiProblem).message });
    else onDone();
  };
  const field = (name: string) => (problems[name] ? styles.invalid : '');
  return (
    <aside className={runs.card} aria-label={rule.id ? `Edit rule ${rule.id}` : 'New rule'}>
      <div className={runs.cardTop}>
        <span className={runs.cardH}>{rule.id ? `Edit rule ${rule.id}` : 'New rule'}</span>
        <Button size="small" variant="ghost" onClick={onDone}>
          Close
        </Button>
      </div>
      <div className={runs.form}>
        <label>
          Who
          <select
            className={`${runs.select} ${field('who')}`}
            value={rule.who}
            onChange={(e) => change({ who: e.target.value })}
          >
            <option value="*">All assistants</option>
            {rules.assistants.map((a) => (
              <option key={a} value={a}>
                {whoLabel(a)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Action
          <select
            className={runs.select}
            value={rule.action}
            onChange={(e) => change({ action: e.target.value as RuleAction })}
          >
            {Object.entries(rules.actions).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </label>
        {rule.action === 'spend' ? (
          <label>
            More than (US$ per day)
            <input
              className={`${runs.input} ${field('limit_usd')}`}
              inputMode="decimal"
              value={rule.limit_usd ?? ''}
              onChange={(e) => change({ limit_usd: e.target.value })}
              onBlur={() => void validate()}
              aria-invalid={Boolean(problems.limit_usd)}
            />
            {problems.limit_usd ? <span className={styles.fieldError}>{problems.limit_usd}</span> : null}
          </label>
        ) : (
          <label>
            Where
            <input
              className={`${runs.input} ${styles.mono} ${field('where')}`}
              value={rule.where}
              onChange={(e) => change({ where: e.target.value })}
              onBlur={() => void validate()}
              aria-invalid={Boolean(problems.where)}
              aria-describedby="where-help"
            />
            <span id="where-help" className={problems.where ? styles.fieldError : runs.muted}>
              {problems.where ?? 'A folder path (D:\\Work\\*), tasks, calendar, memory, or * for anything'}
            </span>
          </label>
        )}
        <label>
          Decision
          <select
            className={runs.select}
            value={rule.decision}
            onChange={(e) => change({ decision: e.target.value as RuleDecision })}
          >
            {Object.entries(rules.decisions).map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </select>
        </label>
      </div>
      <section className={styles.why} aria-label="Test this rule">
        <strong>Test this rule</strong>
        <div className={styles.filters}>
          <select
            className={runs.select}
            aria-label="Sample assistant"
            value={sample.assistant}
            onChange={(e) => setSample({ ...sample, assistant: e.target.value })}
          >
            {rules.assistants.map((a) => (
              <option key={a} value={a}>
                {whoLabel(a)}
              </option>
            ))}
          </select>
          <span>{rules.actions[rule.action].toLowerCase()}</span>
          {rule.action !== 'spend' ? (
            <input
              className={runs.input}
              aria-label="Sample target"
              value={sample.target}
              onChange={(e) => setSample({ ...sample, target: e.target.value })}
            />
          ) : null}
        </div>
        <div className={styles.row}>
          <Button size="small" variant="secondary" onClick={() => void runTest()} loading={testing.isLoading}>
            Run test
          </Button>
          {result ? (
            <Badge tone={RULE_DECISION[result.decision][1]}>
              Result: {RULE_DECISION[result.decision][0]}
              {result.rule_id
                ? ` (${result.rule_id === 'new' ? 'this rule' : result.rule_id})`
                : ' (no rule)'}
            </Badge>
          ) : null}
        </div>
        {result && !result.this_rule_decided ? (
          <span className={runs.muted}>Another rule decided this one: {result.rule || result.reason}</span>
        ) : null}
      </section>
      <div className={runs.actions}>
        {rule.id ? (
          <Button size="small" variant="danger" icon="trash-2" onClick={() => void remove()}>
            Delete rule
          </Button>
        ) : null}
        <Button size="small" variant="ghost" onClick={onDone}>
          Cancel
        </Button>
        <Button size="small" variant="primary" onClick={() => void submit()} loading={saving.isLoading}>
          Save rule
        </Button>
      </div>
    </aside>
  );
}

export function RulesScreen() {
  const rules = useGetRulesQuery();
  const [editing, setEditing] = useState<TrustRule | null>(null);
  if (rules.isLoading) return <SkeletonRows rows={5} label="Loading rules" />;
  if (rules.isError || !rules.data) {
    return (
      <ListError problem={rules.error as ApiProblem} what="the rules" onRetry={() => void rules.refetch()} />
    );
  }
  const data = rules.data;
  return (
    <div className={runs.page}>
      <header className={runs.head}>
        <div>
          <h1>Rules</h1>
          <p className={runs.muted}>
            What each assistant may do. Rules are settings, not code. The strictest match wins.
          </p>
        </div>
        <Button variant="primary" icon="plus" onClick={() => setEditing({ ...NEW_RULE })}>
          Add rule
        </Button>
      </header>
      <div className={runs.layout}>
        <div className={runs.column}>
          <section className={runs.card}>
            <table className={runs.table} aria-label="Rules">
              <thead>
                <tr>
                  <th>Rule</th>
                  <th>Who</th>
                  <th>Action</th>
                  <th>Where</th>
                  <th>Decision</th>
                </tr>
              </thead>
              <tbody>
                {data.rules.map((r) => (
                  <tr key={r.id} aria-selected={editing?.id === r.id}>
                    <td>
                      <Button
                        size="small"
                        variant="ghost"
                        onClick={() => setEditing(r)}
                        aria-label={`Edit rule ${r.id}`}
                      >
                        {r.id}
                      </Button>
                    </td>
                    <td>{whoLabel(r.who)}</td>
                    <td>
                      {r.action === 'spend'
                        ? `Spend more than $${r.limit_usd} per day`
                        : data.actions[r.action]}
                    </td>
                    <td className={styles.mono}>
                      {r.action === 'spend' ? 'models' : r.where === '*' ? 'anything' : r.where}
                    </td>
                    <td>
                      <Badge tone={RULE_DECISION[r.decision][1]}>{RULE_DECISION[r.decision][0]}</Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
          <section className={runs.card} aria-label="Summary">
            <dl className={runs.facts}>
              <div>
                <dt>Daily spend limit</dt>
                <dd>
                  {data.summary.daily_spend_limit_usd
                    ? `$${data.summary.daily_spend_limit_usd} per assistant`
                    : 'none'}
                </dd>
              </div>
              <div>
                <dt>Allowed folders</dt>
                <dd>{data.summary.folders.length}</dd>
              </div>
              <div>
                <dt>Ask-first requests expire after</dt>
                <dd>{Math.round(data.approval_timeout_seconds / 60)} min</dd>
              </div>
              <div>
                <dt>Last change</dt>
                <dd>{data.changed_at.slice(0, 16).replace('T', ' ')}</dd>
              </div>
            </dl>
          </section>
        </div>
        {editing ? (
          <RuleEditor
            key={editing.id || 'new'}
            rules={data}
            draft={editing}
            onDone={() => setEditing(null)}
          />
        ) : null}
      </div>
    </div>
  );
}
