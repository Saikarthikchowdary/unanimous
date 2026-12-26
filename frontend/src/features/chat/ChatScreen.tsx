import { useCallback, useState, type KeyboardEvent } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router';
import { useGetConversationQuery, useListConversationsQuery } from '../../api/chatApi';
import { lumiApi, useGetStatusQuery } from '../../api/lumiApi';
import type { ApiProblem } from '../../api/problems';
import type { ChatMessage, ChatResult, Conversation } from '../../api/types';
import { useAppDispatch } from '../../app/hooks';
import { Chip } from '../../components/Badge';
import { SafeMarkdown } from '../../components/SafeMarkdown';
import { Banner } from '../../components/Banner';
import { Button } from '../../components/Button';
import { Icon } from '../../components/Icon';
import { SkeletonRows, StatePanel } from '../../components/Panel';
import { friendlyDay } from '../../lib/tz';
import { useTimeZone } from '../../lib/useTimeZone';
import { ListError } from '../records/ListStates';
import styles from './Chat.module.scss';
import { assistantLabel, CHAT_ASSISTANTS } from './assistants';
import { ActionCards, CostLine, FailedReply } from './TurnParts';
import { useChatStream, type ChatTurn } from './useChatStream';

export const MAX_MESSAGE = 20_000;
/** Longer messages are folded behind "Show more" so one paste cannot push the conversation away. */
export const FOLD_AT = 1_200;

export function ChatScreen() {
  const { conversationId = null } = useParams();
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const status = useGetStatusQuery();
  const list = useListConversationsQuery();
  const conversation = useGetConversationQuery(conversationId ?? '', { skip: !conversationId });
  const [params] = useSearchParams();
  // A conversation belongs to the assistant that answered in it; a new chat uses the chosen tab.
  const answeredBy = conversation.data?.messages.findLast((m) => m.role === 'assistant')?.data?.assistant;
  const chosen = params.get('assistant');
  const assistant =
    (conversationId ? answeredBy : null) ??
    (CHAT_ASSISTANTS.some((a) => a.name === chosen) ? chosen! : 'general');

  const onFinished = useCallback(
    (result: ChatResult) => {
      dispatch(lumiApi.util.invalidateTags(['Conversation', 'Status']));
      if (result.conversation_id !== conversationId) void navigate(`/chat/${result.conversation_id}`);
    },
    [dispatch, navigate, conversationId],
  );
  const chat = useChatStream({ onFinished });
  const keyMissing = status.data?.llm.key_present === false;

  const saved = conversationId ? (conversation.data?.messages ?? []) : [];
  // A finished reply stays on screen until the reloaded conversation contains it (no flicker, no gap).
  const showTurn =
    chat.turn.phase !== 'idle' ||
    (chat.turn.result !== null && !saved.some((m) => m.id === chat.turn.result?.message_id));

  const startNew = (name = assistant) => {
    chat.clear();
    void navigate(name === 'general' ? '/chat' : `/chat?assistant=${name}`);
  };

  return (
    <div className={styles.layout}>
      <aside className={styles.side} aria-label="Conversations">
        <Button variant="primary" icon="plus" onClick={() => startNew()}>
          New chat
        </Button>
        <ConversationList
          list={list}
          current={conversationId}
          onOpen={(id) => {
            chat.clear();
            void navigate(`/chat/${id}`);
          }}
        />
      </aside>

      <section className={styles.main} aria-label="Chat">
        <header className={styles.head}>
          <h1 className={styles.title}>
            {conversation.data?.title || (conversationId ? 'Conversation' : 'New chat')}
          </h1>
          <span className={styles.muted}>{assistantLabel(assistant)} assistant</span>
        </header>
        <div className={styles.tabs} role="group" aria-label="Talk to">
          {CHAT_ASSISTANTS.map((a) => (
            <button
              key={a.name}
              type="button"
              className={a.name === assistant ? styles.tabOn : styles.tab}
              aria-pressed={a.name === assistant}
              onClick={() => a.name !== assistant && startNew(a.name)}
            >
              <Icon name={a.icon} size={14} /> {a.label}
            </button>
          ))}
        </div>

        {keyMissing ? (
          <Banner tone="warn" icon="key-round" title="No API key, so Lumi cannot write replies.">
            Add {status.data?.llm.key_env ?? 'your key'} to the backend's .env file and restart it. Reading
            past conversations still works. <Link to="/settings">Open settings</Link>
          </Banner>
        ) : null}

        <div className={styles.thread} aria-live="off">
          {conversationId && conversation.isLoading ? (
            <SkeletonRows rows={3} label="Loading the conversation" />
          ) : null}
          {conversationId && conversation.isError && !conversation.data ? (
            <ListError
              problem={conversation.error as ApiProblem}
              what="this conversation"
              onRetry={() => void conversation.refetch()}
            />
          ) : null}
          {!conversationId && !showTurn ? (
            <StatePanel
              illustration="empty-inbox"
              title={`Ask the ${assistantLabel(assistant).toLowerCase()} assistant`}
            >
              Your messages and Lumi's replies stay on this computer. Only the text you send goes to the
              model.
            </StatePanel>
          ) : null}
          {saved.map((m) => (
            <MessageBubble key={m.id} message={m} />
          ))}
          {showTurn ? (
            <LiveTurn
              turn={chat.turn}
              onRetry={chat.retry}
              onContinue={() => void chat.resume(conversationId)}
            />
          ) : null}
          {chat.turn.recovered ? (
            <p className={styles.note} role="status">
              The reply had been finished and saved after all. Nothing was sent again.
            </p>
          ) : null}
        </div>

        <Composer
          busy={chat.busy}
          disabled={keyMissing}
          onSend={(text) => void chat.send(text, { conversationId, assistant })}
          onStop={chat.stop}
        />
      </section>
    </div>
  );
}

function ConversationList({
  list,
  current,
  onOpen,
}: {
  list: { data?: Conversation[]; isLoading: boolean; isError: boolean; refetch: () => unknown };
  current: string | null;
  onOpen: (id: string) => void;
}) {
  const zone = useTimeZone();
  if (list.isLoading) return <SkeletonRows rows={4} label="Loading conversations" />;
  if (list.isError && !list.data) {
    return (
      <p className={styles.error} role="alert">
        Could not load conversations.{' '}
        <button type="button" className={styles.link} onClick={() => void list.refetch()}>
          Try again
        </button>
      </p>
    );
  }
  const items = list.data ?? [];
  if (!items.length) return <p className={styles.muted}>No conversations yet.</p>;
  return (
    <ul className={styles.convos}>
      {items.map((c) => (
        <li key={c.id}>
          <button
            type="button"
            className={`${styles.convo} ${c.id === current ? styles.convoOn : ''}`}
            aria-current={c.id === current ? 'page' : undefined}
            onClick={() => onOpen(c.id)}
          >
            <span className={styles.convoTitle}>{c.title || 'Untitled'}</span>
            <span className={styles.muted}>{friendlyDay(c.last_activity_at, zone)}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}

/** Text as typed: every character kept, long lines wrapped, long messages folded. */
export function MessageText({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const long = text.length > FOLD_AT;
  const shown = long && !open ? text.slice(0, FOLD_AT) : text;
  return (
    <>
      <div className={styles.text}>
        {shown}
        {long && !open ? '…' : null}
      </div>
      {long ? (
        <button type="button" className={styles.link} aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? 'Show less' : `Show more (${text.length.toLocaleString('en-US')} characters)`}
        </button>
      ) : null}
    </>
  );
}

function MessageBubble({ message }: { message: ChatMessage }) {
  const mine = message.role === 'user';
  const data = message.data ?? {};
  return (
    <article
      className={`${styles.msg} ${mine ? styles.mine : styles.theirs}`}
      aria-label={mine ? 'You' : 'Lumi'}
    >
      {mine ? <MessageText text={message.content} /> : <SafeMarkdown text={message.content} />}
      {!mine && data.actions?.length ? <ActionCards actions={data.actions} /> : null}
      {!mine && (data.model || data.cost_usd) ? <CostLine data={data} /> : null}
    </article>
  );
}

function LiveTurn({
  turn,
  onRetry,
  onContinue,
}: {
  turn: ChatTurn;
  onRetry: () => void;
  onContinue: () => void;
}) {
  const finished = turn.phase === 'idle' && turn.result !== null;
  const unfinished = turn.phase === 'stopped' || turn.phase === 'dropped';
  return (
    <>
      {turn.sent ? (
        <article className={`${styles.msg} ${styles.mine}`} aria-label="You">
          <MessageText text={turn.sent} />
        </article>
      ) : null}
      {turn.phase === 'failed' ? (
        <FailedReply
          problem={turn.problem}
          tried={turn.tried}
          actions={turn.partialActions}
          onRetry={onRetry}
        />
      ) : (
        <article
          className={`${styles.msg} ${styles.theirs} ${unfinished ? styles.unfinished : ''}`}
          aria-label={finished ? 'Lumi' : 'Lumi (reply not finished)'}
          aria-busy={turn.phase === 'streaming'}
        >
          {turn.text ? finished ? <SafeMarkdown text={turn.text} /> : <MessageText text={turn.text} /> : null}
          {turn.phase === 'streaming' ? (
            <p className={styles.meta}>
              <span className={styles.caret} aria-hidden="true" />
              <span role="status">Writing… </span>
              {turn.pieces ? `${turn.pieces} pieces received` : 'waiting for the first words'}
            </p>
          ) : null}
          {finished && turn.result?.actions.length ? <ActionCards actions={turn.result.actions} /> : null}
          {finished && turn.result ? <CostLine data={turn.result} /> : null}
          {turn.phase === 'stopped' ? (
            <div className={styles.endRow} role="status">
              <Chip>Stopped by you</Chip>
              <span className={styles.muted}>Not finished, and not saved.</span>
              <Button size="small" icon="arrow-right" onClick={onContinue}>
                Continue
              </Button>
            </div>
          ) : null}
        </article>
      )}
      {turn.phase === 'dropped' ? (
        <Banner
          tone="error"
          icon="wifi-off"
          role="alert"
          title="Connection lost. This reply is incomplete."
          action={
            <div className={styles.endRow}>
              <Button size="small" icon="refresh-cw" onClick={onRetry}>
                Retry
              </Button>
              <Button size="small" variant="primary" icon="arrow-right" onClick={onContinue}>
                Continue from here
              </Button>
            </div>
          }
        >
          Retry asks again from the start. Continue keeps the text above and asks Lumi to carry on.
        </Banner>
      ) : null}
    </>
  );
}

function Composer({
  busy,
  disabled,
  onSend,
  onStop,
}: {
  busy: boolean;
  disabled: boolean;
  onSend: (text: string) => void;
  onStop: () => void;
}) {
  const [text, setText] = useState('');
  const tooLong = text.length > MAX_MESSAGE;
  const canSend = !busy && !disabled && text.trim().length > 0 && !tooLong;
  const send = () => {
    if (!canSend) return;
    onSend(text);
    setText('');
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      send();
    }
  };
  return (
    <form
      className={styles.composer}
      onSubmit={(e) => {
        e.preventDefault();
        send();
      }}
    >
      <label htmlFor="chat-message" className={styles.srOnly}>
        Message
      </label>
      <textarea
        id="chat-message"
        className={styles.input}
        rows={2}
        value={text}
        placeholder={disabled ? 'Add an API key to chat' : 'Message Lumi'}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={onKey}
        aria-invalid={tooLong}
        aria-describedby="chat-help"
      />
      <div className={styles.composerFoot}>
        <span id="chat-help" className={tooLong ? styles.error : styles.muted}>
          {tooLong
            ? `Too long: ${text.length.toLocaleString('en-US')} of ${MAX_MESSAGE.toLocaleString('en-US')} characters`
            : 'Enter to send · Shift+Enter for a new line'}
        </span>
        {busy ? (
          <Button variant="danger" icon="x" onClick={onStop}>
            Stop
          </Button>
        ) : (
          <Button type="submit" variant="primary" icon="arrow-right" disabled={!canSend}>
            Send
          </Button>
        )}
      </div>
    </form>
  );
}
