/**
 * Presentation & email. The presentation is shown in a sandboxed frame (see sandbox.ts) and can be
 * downloaded. Emails are drafts only: there is no send button, and nothing here can send one.
 */
import { useState } from 'react';
import { Link } from 'react-router';
import type { ApiProblem } from '../../api/problems';
import type { Run } from '../../api/types';
import { useGetArtifactQuery, useListRunsQuery, useStartRunMutation } from '../../api/workflowsApi';
import { Badge } from '../../components/Badge';
import { Banner } from '../../components/Banner';
import { Button } from '../../components/Button';
import { SkeletonRows, StatePanel } from '../../components/Panel';
import { useToast } from '../../components/toast';
import { ListError } from '../records/ListStates';
import { STATUS_WORDS, runTitle, shortId } from '../runs/runWords';
import styles from '../runs/Runs.module.scss';
import { SANDBOX, downloadHtml, sandboxDoc } from './sandbox';

interface EmailOutput {
  summary?: string;
  asks?: { ask: string; from: string; quote: string }[];
  proposed_actions?: { action: string; why: string; status: string }[];
  draft?: { subject: string; body: string };
  note?: string;
  /** UI M8: text in the email that tried to give the assistant orders */
  blocked?: { quote: string; why: string }[];
}

function Presentation({ run }: { run: Run }) {
  const page = useGetArtifactQuery(run.id);
  const toast = useToast();
  const title = runTitle(run);
  if (page.isLoading) return <SkeletonRows rows={4} label="Loading the presentation" />;
  if (page.isError || typeof page.data !== 'string') {
    return (
      <ListError
        problem={page.error as ApiProblem}
        what="the presentation"
        onRetry={() => void page.refetch()}
      />
    );
  }
  const html = page.data;
  return (
    <section className={styles.card} aria-label="Presentation">
      <div className={styles.cardTop}>
        <span className={styles.cardH}>{title}</span>
        <span className={styles.actions}>
          <Link to={`/runs/${run.id}`}>See the run</Link>
          <Button
            size="small"
            variant="secondary"
            onClick={() => {
              if (
                !downloadHtml(html, `${title.replace(/[^\w-]+/g, '-').toLowerCase() || 'presentation'}.html`)
              ) {
                toast({ tone: 'error', text: 'This browser cannot save the file.' });
              }
            }}
          >
            Download HTML
          </Button>
        </span>
      </div>
      <iframe
        className={styles.frame}
        title={`Presentation: ${title}`}
        sandbox={SANDBOX}
        referrerPolicy="no-referrer"
        srcDoc={sandboxDoc(html)}
      />
      <p className={styles.muted}>
        Shown in a sealed frame: the page cannot read this app, your token or your data, and cannot load
        anything from the internet.
      </p>
    </section>
  );
}

function EmailDraft({ run }: { run: Run }) {
  const out = (run.output ?? {}) as EmailOutput;
  const toast = useToast();
  const copy = async () => {
    const text = `Subject: ${out.draft?.subject ?? ''}\n\n${out.draft?.body ?? ''}`;
    try {
      await navigator.clipboard.writeText(text);
      toast({ tone: 'success', text: 'Draft copied. Paste it into your mail program.' });
    } catch {
      toast({ tone: 'error', text: 'Copying is not allowed here. Select the text and copy it.' });
    }
  };
  return (
    <section className={styles.card} aria-label={`Email draft #${shortId(run.id)}`}>
      <div className={styles.cardTop}>
        <span className={styles.cardH}>Draft: {out.draft?.subject || runTitle(run)}</span>
        <span className={styles.actions}>
          <Badge tone="neutral">Draft · not sent</Badge>
          <Link to={`/runs/${run.id}`}>See the run</Link>
        </span>
      </div>
      {out.blocked?.length ? (
        <Banner
          tone="error"
          icon="shield-alert"
          title="Blocked: hidden instructions in this email"
          role="alert"
        >
          {out.blocked.map((b) => (
            <span key={b.quote}>
              “{b.quote}”
              <br />
            </span>
          ))}
          Why: {out.blocked[0]!.why}. See it in the <Link to="/audit">audit log</Link>.
        </Banner>
      ) : null}
      {out.summary ? <p>{out.summary}</p> : null}
      {out.asks?.length ? (
        <>
          <span className={styles.muted}>What they ask of you</span>
          <ul className={styles.lines}>
            {out.asks.map((a) => (
              <li key={a.ask}>
                {a.ask} {a.quote ? <span className={styles.quote}>“{a.quote}”</span> : null}
              </li>
            ))}
          </ul>
        </>
      ) : null}
      {out.proposed_actions?.length ? (
        <>
          <span className={styles.muted}>Suggested, not done: you decide</span>
          <ul className={styles.lines}>
            {out.proposed_actions.map((a) => (
              <li key={a.action}>{a.action}</li>
            ))}
          </ul>
        </>
      ) : null}
      <pre className={styles.code}>{out.draft?.body ?? 'The draft is not ready.'}</pre>
      <div className={styles.actions}>
        <Button
          size="small"
          variant="secondary"
          icon="copy"
          onClick={() => void copy()}
          disabled={!out.draft}
        >
          Copy draft
        </Button>
      </div>
    </section>
  );
}

function NewRun() {
  const [kind, setKind] = useState<'presentation' | 'email'>('presentation');
  const [text, setText] = useState('');
  const [start, starting] = useStartRunMutation();
  const toast = useToast();
  const submit = async () => {
    const input = kind === 'presentation' ? { topic: text } : { message: text };
    const result = await start({ kind, input });
    if ('error' in result) toast({ tone: 'error', text: (result.error as ApiProblem).message });
    else {
      setText('');
      toast({ tone: 'success', text: 'Started. It appears below when it is done.' });
    }
  };
  return (
    <section className={styles.card} aria-label="Make something new">
      <div className={styles.form}>
        <label>
          Make
          <select
            className={styles.select}
            value={kind}
            onChange={(e) => setKind(e.target.value as typeof kind)}
          >
            <option value="presentation">a presentation about a topic</option>
            <option value="email">a reply draft to an email</option>
          </select>
        </label>
        <label>
          {kind === 'presentation' ? 'Topic' : 'The email you received'}
          <textarea className={styles.textarea} value={text} onChange={(e) => setText(e.target.value)} />
        </label>
        <div className={styles.actions}>
          <Button
            variant="primary"
            onClick={() => void submit()}
            disabled={!text.trim()}
            loading={starting.isLoading}
          >
            Start
          </Button>
        </div>
      </div>
    </section>
  );
}

export function PresentPage() {
  const runs = useListRunsQuery();
  const [chosen, setChosen] = useState<string | null>(null);
  if (runs.isLoading) return <SkeletonRows rows={4} label="Loading" />;
  if (runs.isError)
    return (
      <ListError problem={runs.error as ApiProblem} what="the results" onRetry={() => void runs.refetch()} />
    );
  const all = runs.data ?? [];
  const decks = all.filter(
    (r) => r.kind === 'presentation' && r.output && ['succeeded', 'partial'].includes(r.status),
  );
  const emails = all.filter((r) => r.kind === 'email' && r.output?.draft);
  const deck = decks.find((r) => r.id === chosen) ?? decks[0];
  return (
    <>
      <header className={styles.head}>
        <div>
          <h1>Presentation &amp; email</h1>
          <p className={styles.muted}>Slides from your documents, and reply drafts</p>
        </div>
      </header>
      <NewRun />
      <h2>Presentation</h2>
      {deck ? (
        <>
          {decks.length > 1 ? (
            <label className={styles.actions}>
              Show
              <select className={styles.select} value={deck.id} onChange={(e) => setChosen(e.target.value)}>
                {decks.map((d) => (
                  <option key={d.id} value={d.id}>
                    {runTitle(d)} (#{shortId(d.id)}, {STATUS_WORDS[d.status][0].toLowerCase()})
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          <Presentation key={deck.id} run={deck} />
        </>
      ) : (
        <StatePanel illustration="empty-list" title="No presentation yet">
          Give a topic above and the assistant builds the slides from your documents.
        </StatePanel>
      )}
      <h2>Email drafts</h2>
      <Banner tone="info" title="Nothing is ever sent from here">
        These are drafts. Copy one into your mail program if you want to use it.
      </Banner>
      {emails.length ? (
        emails.map((r) => <EmailDraft key={r.id} run={r} />)
      ) : (
        <p className={styles.muted}>No drafts yet.</p>
      )}
    </>
  );
}
