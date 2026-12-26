/**
 * Documents · Ask: questions about your own documents, answered with their sources.
 *
 * - The answer comes from the documents assistant (streamed like chat). Its "[S1]" marks become
 *   numbered chips; each opens that passage with the matching text marked (lib/marking.ts).
 * - Sources are listed beside the answer: file, place (page, sheet, section), date, and a short
 *   piece of the passage around the match.
 * - When the documents do not answer it, a clear "I could not find this" screen says what was
 *   searched, where, and how close the best match came. Lumi did not guess.
 * - Contradictions found while answering are shown side by side under the answer.
 * - Nothing from outside the allowed folders is shown (reach.ts): a second check after the backend's.
 *
 * Where you are lives in the address: ?c=<conversation>&m=<answer>&s=<source>, so the back button
 * closes a passage and an answer can be linked to.
 */
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react';
import { Link, useSearchParams } from 'react-router';
import { useGetConversationQuery } from '../../api/chatApi';
import { useListWorkspacesQuery } from '../../api/filesApi';
import { useGetDocumentQuery, useGetKnowledgeStatusQuery } from '../../api/knowledgeApi';
import { lumiApi, useGetStatusQuery } from '../../api/lumiApi';
import type { ChatResult, TurnData, TurnSource } from '../../api/types';
import { useAppDispatch } from '../../app/hooks';
import { Badge } from '../../components/Badge';
import { Banner } from '../../components/Banner';
import { Button } from '../../components/Button';
import { Dialog } from '../../components/Dialog';
import { SkeletonRows, StatePanel } from '../../components/Panel';
import { SafeMarkdown } from '../../components/SafeMarkdown';
import { citingText, hasMarks, markPassage, window } from '../../lib/marking';
import { CostLine, FailedReply } from '../chat/TurnParts';
import { useChatStream } from '../chat/useChatStream';
import { ConflictCard } from './ConflictCard';
import { Marked } from './Marked';
import { allowedNames, displayPath, fileName, inReach } from './reach';
import { couldNotFind } from './logic';
import styles from './Knowledge.module.scss';

interface Answer {
  id: string;
  question: string;
  reply: string;
  data: TurnData;
}

function placeOf(source: TurnSource): string {
  return [
    displayPath(source.workspace, source.path),
    source.location,
    source.version_label ? `version ${source.version_label}` : '',
    source.modified ? `changed ${source.modified}` : '',
  ]
    .filter(Boolean)
    .join(' · ');
}

function CouldNotFind({
  answer,
  kind,
  reach,
}: {
  answer: Answer;
  kind: 'not_found' | 'no_access';
  reach: string[];
}) {
  const searches = answer.data.searches ?? [];
  const best = Math.max(...searches.map((s) => s.best_relevance));
  const needed = searches[0]?.min_relevance ?? 0;
  if (kind === 'no_access') {
    return (
      <StatePanel
        illustration="not-found"
        title="The documents assistant may not read any folder"
        role="status"
      >
        Its reach is set in the backend settings (kb_access). Until it has a folder, it cannot answer from
        documents.
      </StatePanel>
    );
  }
  return (
    <section className={styles.card} aria-label="I could not find this">
      <StatePanel illustration="not-found" title="I could not find this in your documents" role="status">
        None of your indexed documents answers “{answer.question}” well enough, so Lumi did not guess.
      </StatePanel>
      <dl className={styles.facts}>
        <dt>Searched for</dt>
        <dd>{searches.map((s) => `“${s.query}”`).join(', ')}</dd>
        <dt>Closest match</dt>
        <dd>
          {best.toFixed(2)} (an answer needs {needed.toFixed(2)})
        </dd>
        <dt>Folders searched</dt>
        <dd>{reach.length ? reach.join(', ') : 'none'}</dd>
      </dl>
      <ul className={styles.problems}>
        <li>Try the words your documents use (a name, a number, a title).</li>
        <li>
          Is the document in an indexed folder? <Link to="/documents">See the folders</Link>, and the files
          that could not be read.
        </li>
      </ul>
      {answer.reply ? <p className={styles.muted}>Lumi said: {answer.reply}</p> : null}
    </section>
  );
}

function AnswerView({
  answer,
  conversationId,
  reach,
  selected,
  onSelect,
}: {
  answer: Answer;
  conversationId: string;
  reach: string[];
  selected: boolean;
  onSelect: () => void;
}) {
  const [comparing, setComparing] = useState(false);
  const missing = couldNotFind(answer.data);
  const conflicts = answer.data.conflicts ?? [];
  const sources = answer.data.sources ?? [];
  const first = sources.find((s) => s.cited && s.why) ?? sources.find((s) => s.why);
  return (
    <>
      <p className={styles.question}>{answer.question}</p>
      {missing ? (
        <CouldNotFind answer={answer} kind={missing} reach={reach} />
      ) : (
        <article className={styles.answer} aria-label="Answer" aria-current={selected ? 'true' : undefined}>
          <SafeMarkdown
            text={answer.reply}
            cite={{ href: (n) => `/documents/ask?c=${conversationId}&m=${answer.id}&s=${n}` }}
          />
          {first ? (
            <p className={styles.how}>
              Found by keyword and by meaning, then re-ranked: source {first.n} ranked first ({first.why}).
            </p>
          ) : null}
          {(answer.data.warnings ?? []).map((w) => (
            <p key={w.kind} className={styles.how}>
              <Badge tone="warn">Check this</Badge> {w.message}
            </p>
          ))}
          <div className={styles.actions}>
            {conflicts.length ? (
              <>
                <Badge tone="warn">
                  {conflicts.length === 1
                    ? 'Contradiction found'
                    : `${conflicts.length} contradictions found`}
                </Badge>
                <button type="button" className={styles.linkBtn} onClick={() => setComparing(!comparing)}>
                  {comparing ? 'Hide the comparison' : 'Compare the sources'}
                </button>
              </>
            ) : null}
            {sources.length && !selected ? (
              <button type="button" className={styles.linkBtn} onClick={onSelect}>
                Show its sources
              </button>
            ) : null}
          </div>
          {comparing
            ? conflicts
                .filter((c) => reach.includes(c.a.workspace) && reach.includes(c.b.workspace))
                .map((c) => (
                  <ConflictCard
                    key={c.id}
                    conflict={c}
                    actions={
                      <Link to="/documents/quality" className={styles.how}>
                        Decide which is right on the Contradictions page
                      </Link>
                    }
                  />
                ))
            : null}
          <CostLine data={answer.data} />
        </article>
      )}
    </>
  );
}

function SourceCard({
  source,
  clue,
  open,
  href,
}: {
  source: TurnSource;
  clue: string;
  open: boolean;
  href: string;
}) {
  const doc = useGetDocumentQuery(source.document_id ?? '', { skip: !source.document_id });
  const passage = doc.data?.passages?.find((p) => p.id === source.chunk_id);
  const pieces = passage ? markPassage(passage.text, clue) : null;
  return (
    <li className={`${styles.source} ${open ? styles.sourceOn : ''}`} aria-label={`Source ${source.n}`}>
      <span className={styles.sourceName}>
        <span className={styles.num}>{source.n}</span>
        {fileName(source.path)}
        {!source.cited ? <span className={styles.muted}>(given, not cited)</span> : null}
      </span>
      <span className={styles.where}>{placeOf(source)}</span>
      {source.freshness && source.freshness !== 'current' ? (
        <Badge tone="warn">{source.freshness}</Badge>
      ) : null}
      {pieces ? (
        <span>
          <Marked pieces={window(pieces, 70)} />
        </span>
      ) : doc.isError ? (
        <span className={styles.muted}>This passage is no longer in the index (the file changed since).</span>
      ) : null}
      <Link to={href}>Open the passage</Link>
    </li>
  );
}

function SourcesPanel({
  answer,
  conversationId,
  allowed,
  openSource,
}: {
  answer: Answer | null;
  conversationId: string | null;
  allowed: Set<string> | null;
  openSource: number | null;
}) {
  const sources = answer?.data.sources ?? [];
  const shown = sources.filter((s) => inReach(s.workspace, allowed));
  const held = sources.length - shown.length;
  return (
    <aside className={styles.card} aria-label="Sources">
      <div className={styles.cardTop}>
        <span className={styles.cardH}>Sources</span>
        <span className={styles.muted}>{(answer?.data.cited ?? []).length} used</span>
      </div>
      {!answer || !sources.length ? (
        <p className={styles.muted}>The documents an answer used are listed here.</p>
      ) : (
        <ul className={styles.sources}>
          {shown.map((s) => (
            <SourceCard
              key={s.n}
              source={s}
              clue={citingText(answer.reply, s.n) || answer.question}
              open={openSource === s.n}
              href={`/documents/ask?c=${conversationId}&m=${answer.id}&s=${s.n}`}
            />
          ))}
        </ul>
      )}
      {held > 0 ? (
        <Banner tone="warn" title={held === 1 ? '1 source is not shown' : `${held} sources are not shown`}>
          Its folder is not one of your allowed folders any more, so its text stays hidden.
        </Banner>
      ) : null}
      <p className={styles.muted}>Only files inside your allowed folders can appear here.</p>
    </aside>
  );
}

function PassageDialog({
  answer,
  n,
  allowed,
  onClose,
}: {
  answer: Answer;
  n: number;
  allowed: Set<string> | null;
  onClose: () => void;
}) {
  const source = answer.data.sources?.find((s) => s.n === n) ?? null;
  const visible = source !== null && inReach(source.workspace, allowed);
  const doc = useGetDocumentQuery(source?.document_id ?? '', { skip: !visible || !source?.document_id });
  const passages = doc.data?.passages ?? [];
  const start = Math.max(
    0,
    passages.findIndex((p) => p.id === source?.chunk_id),
  );
  const [offset, setOffset] = useState(0);
  const index = Math.min(Math.max(start + offset, 0), Math.max(passages.length - 1, 0));
  const passage = passages[index];
  const clue = citingText(answer.reply, n) || answer.question;
  const pieces = passage ? markPassage(passage.text, clue) : [];
  const matches = pieces.filter((p, i) => p.level > 0 && (pieces[i - 1]?.level ?? 0) === 0).length;
  const [match, setMatch] = useState(0);
  const box = useRef<HTMLDivElement>(null);

  const go = useCallback((to: number) => {
    setMatch(to);
    box.current?.querySelector(`[data-match="${to}"]`)?.scrollIntoView?.({ block: 'center' });
  }, []);
  useEffect(() => {
    box.current?.querySelector('[data-match="0"]')?.scrollIntoView?.({ block: 'center' });
  }, [passage?.id]);

  return (
    <Dialog
      open
      title={source ? `Source ${n}: ${visible ? fileName(source.path) : 'not shown'}` : `Source ${n}`}
      onClose={onClose}
      actions={
        <Button variant="secondary" onClick={onClose}>
          Close
        </Button>
      }
    >
      {!source ? (
        <p>This answer has no source {n}.</p>
      ) : !visible ? (
        <Banner tone="warn" title="This source is not shown">
          Its folder is not one of your allowed folders any more, so its text stays hidden.
        </Banner>
      ) : doc.isLoading ? (
        <SkeletonRows rows={3} label="Loading the passage" />
      ) : !passage ? (
        <Banner tone="info" title="This passage is no longer in the index">
          The file changed after the answer was written. Ask again to get the current text.
        </Banner>
      ) : (
        <div className={styles.picker}>
          <span className={styles.where}>
            {displayPath(source.workspace, source.path)}
            {passage.location ? ` · ${passage.location}` : ''}
            {passages.length > 1 ? ` · passage ${index + 1} of ${passages.length}` : ''}
          </span>
          <div className={styles.markNav}>
            {matches ? (
              <>
                <span>
                  Match {Math.min(match, matches - 1) + 1} of {matches}
                </span>
                <Button size="small" variant="ghost" disabled={match <= 0} onClick={() => go(match - 1)}>
                  Previous match
                </Button>
                <Button
                  size="small"
                  variant="ghost"
                  disabled={match >= matches - 1}
                  onClick={() => go(match + 1)}
                >
                  Next match
                </Button>
              </>
            ) : (
              <span className={styles.muted}>
                No words of the answer appear in this passage{offset ? '' : ': read it to check the claim'}.
              </span>
            )}
          </div>
          <div className={styles.passage} ref={box} aria-label="Passage" tabIndex={0}>
            <Marked pieces={pieces} />
          </div>
          {passages.length > 1 ? (
            <div className={styles.actions}>
              <Button
                size="small"
                variant="ghost"
                icon="chevron-left"
                disabled={index === 0}
                onClick={() => {
                  setOffset(offset - 1);
                  setMatch(0);
                }}
              >
                Passage before
              </Button>
              <Button
                size="small"
                variant="ghost"
                icon="chevron-right"
                disabled={index >= passages.length - 1}
                onClick={() => {
                  setOffset(offset + 1);
                  setMatch(0);
                }}
              >
                Passage after
              </Button>
            </div>
          ) : null}
          {hasMarks(pieces) ? (
            <p className={styles.muted}>
              Marked: the sentence that matches the answer, and in bold the words and numbers it used.
            </p>
          ) : null}
        </div>
      )}
    </Dialog>
  );
}

export function AskPage() {
  const dispatch = useAppDispatch();
  const [params, setParams] = useSearchParams();
  const conversationId = params.get('c');
  const selectedId = params.get('m');
  const openSource = Number(params.get('s')) || null;
  const conversation = useGetConversationQuery(conversationId ?? '', { skip: !conversationId });
  const workspaces = useListWorkspacesQuery();
  const knowledge = useGetKnowledgeStatusQuery();
  const status = useGetStatusQuery();
  const allowed = allowedNames(workspaces.data);
  const reach = (knowledge.data?.reach.documents ?? []).filter((w) => inReach(w, allowed));
  const [text, setText] = useState('');

  const onFinished = useCallback(
    (result: ChatResult) => {
      dispatch(lumiApi.util.invalidateTags(['Conversation', 'Status']));
      setParams({ c: result.conversation_id });
    },
    [dispatch, setParams],
  );
  const chat = useChatStream({ onFinished });

  const messages = conversationId ? (conversation.data?.messages ?? []) : [];
  const answers: Answer[] = [];
  messages.forEach((m, i) => {
    const before = messages[i - 1];
    if (m.role === 'assistant') {
      answers.push({
        id: m.id,
        question: before?.role === 'user' ? before.content : '',
        reply: m.content,
        data: m.data ?? {},
      });
    }
  });
  const result = chat.turn.result;
  if (result && !answers.some((a) => a.id === result.message_id)) {
    answers.push({ id: result.message_id, question: chat.turn.sent, reply: result.reply, data: result });
  }
  const selected = answers.find((a) => a.id === selectedId) ?? answers[answers.length - 1] ?? null;
  const live = chat.turn.phase !== 'idle';

  const ask = (event: FormEvent) => {
    event.preventDefault();
    const question = text.trim();
    if (!question || chat.busy) return;
    setText('');
    void chat.send(question, {
      conversationId: result?.conversation_id ?? conversationId,
      assistant: 'documents',
    });
  };

  if (knowledge.isLoading) return <SkeletonRows rows={3} label="Loading" />;
  const nothingIndexed = knowledge.data && knowledge.data.sources.length === 0;

  return (
    <>
      <header className={styles.head}>
        <div>
          <h1>Ask your documents</h1>
          <p className={styles.muted}>Answers always show where they came from</p>
        </div>
        {answers.length ? (
          <Button
            variant="secondary"
            icon="plus"
            onClick={() => {
              chat.clear();
              setParams({});
            }}
          >
            New question
          </Button>
        ) : null}
      </header>
      {status.data?.llm.key_present === false ? (
        <Banner tone="warn" title="No LLM key" role="alert">
          Answers need a model. Add your key to the backend's .env file; searching and the folders work
          without it.
        </Banner>
      ) : null}
      {nothingIndexed ? (
        <StatePanel
          illustration="empty-list"
          title="No folder is indexed yet"
          action={
            <Link to="/documents" className={styles.linkBtn}>
              Choose a folder to index
            </Link>
          }
        >
          Lumi can only answer from documents it has indexed.
        </StatePanel>
      ) : (
        <div className={styles.layout}>
          <div className={styles.column}>
            {conversationId && conversation.isLoading ? (
              <SkeletonRows rows={2} label="Loading the answers" />
            ) : null}
            {answers.map((a) => (
              <AnswerView
                key={a.id}
                answer={a}
                conversationId={result?.conversation_id ?? conversationId ?? ''}
                reach={reach}
                selected={a.id === selected?.id}
                onSelect={() => setParams({ c: result?.conversation_id ?? conversationId ?? '', m: a.id })}
              />
            ))}
            {live ? (
              <>
                <p className={styles.question}>{chat.turn.sent}</p>
                {chat.turn.phase === 'streaming' ? (
                  <article className={styles.answer} aria-label="Answer being written" aria-busy="true">
                    <p>{chat.turn.text || 'Searching your documents…'}</p>
                    <div className={styles.actions}>
                      <Button size="small" variant="ghost" onClick={chat.stop}>
                        Stop
                      </Button>
                    </div>
                  </article>
                ) : chat.turn.phase === 'stopped' || chat.turn.phase === 'dropped' ? (
                  <Banner
                    tone="warn"
                    title={
                      chat.turn.phase === 'stopped'
                        ? 'Stopped before the answer was finished'
                        : 'The connection was lost before the answer was finished'
                    }
                    action={
                      <Button size="small" variant="secondary" onClick={chat.retry}>
                        Ask again
                      </Button>
                    }
                  >
                    {chat.turn.text ? `So far: ${chat.turn.text}` : 'Nothing was written yet.'}
                  </Banner>
                ) : (
                  <FailedReply
                    problem={chat.turn.problem}
                    tried={chat.turn.tried}
                    actions={chat.turn.partialActions}
                    onRetry={chat.retry}
                  />
                )}
              </>
            ) : null}
            {!answers.length && !live ? (
              <p className={styles.muted}>
                Ask something your documents should know, for example “Which budget number is right for
                Alpha?”
              </p>
            ) : null}
            <form className={styles.askBox} onSubmit={ask}>
              <input
                className={styles.input}
                aria-label="Ask about your documents"
                placeholder="Ask about your documents…"
                value={text}
                onChange={(e) => setText(e.target.value)}
              />
              <Button type="submit" variant="primary" disabled={chat.busy || !text.trim()}>
                Ask
              </Button>
            </form>
          </div>
          <SourcesPanel
            answer={selected}
            conversationId={result?.conversation_id ?? conversationId}
            allowed={allowed}
            openSource={openSource}
          />
        </div>
      )}
      {selected && openSource ? (
        <PassageDialog
          key={`${selected.id}-${openSource}`}
          answer={selected}
          n={openSource}
          allowed={allowed}
          onClose={() => {
            const next = new URLSearchParams(params);
            next.delete('s');
            setParams(next);
          }}
        />
      ) : null}
    </>
  );
}
