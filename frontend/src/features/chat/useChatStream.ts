/**
 * Sending a chat message and showing the reply as it is written.
 *
 * One reply at a time goes through these phases:
 *
 *   idle ──send──▶ streaming ──done──▶ idle (the saved reply is now in the conversation)
 *                     │  ├──Stop──────▶ stopped  (the request is aborted: the backend really stops)
 *                     │  ├──cut───────▶ dropped  (the connection broke: the text so far is incomplete)
 *                     │  └──error─────▶ failed   (refused, no key, every model failed...)
 *
 * The text that has arrived is kept in a frame buffer (lib/frameBuffer.ts): hundreds of small pieces a
 * second are joined at once, and the screen is updated at most once per frame. That keeps typing and
 * buttons quick while three things run at once.
 *
 * A stopped or cut reply is never shown as if it were finished: it keeps its "Stopped by you" or
 * "Connection lost" label until it is replaced. The backend does not save an unfinished reply (only
 * the user's message), so "Retry" sends the same message again (the backend does not save it twice),
 * and "Continue" first checks whether the backend finished the reply anyway, then asks the assistant
 * to carry on from where the text stopped.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { chatApi } from '../../api/chatApi';
import { isApiProblem, type ApiProblem } from '../../api/problems';
import { streamEvents } from '../../api/stream';
import type { ChatAction, ChatResult, ConversationDetail, FailedTry } from '../../api/types';
import { useAppDispatch, useAppSelector } from '../../app/hooks';
import type { AppDispatch } from '../../app/store';
import { frameBuffer, type FrameBuffer } from '../../lib/frameBuffer';

export type ChatPhase = 'idle' | 'streaming' | 'stopped' | 'dropped' | 'failed';

export interface ChatTurn {
  phase: ChatPhase;
  /** what the user sent (shown above the reply until the conversation is reloaded) */
  sent: string;
  /** the reply so far: never a finished reply unless phase is idle and result is set */
  text: string;
  pieces: number;
  problem: ApiProblem | null;
  /** when no model could answer: every try (model, what went wrong) */
  tried: FailedTry[];
  /** changes the assistant made before it failed */
  partialActions: ChatAction[];
  result: ChatResult | null;
  /** "Continue" found the reply the backend had finished after all */
  recovered: boolean;
}

const EMPTY: ChatTurn = {
  phase: 'idle',
  sent: '',
  text: '',
  pieces: 0,
  problem: null,
  tried: [],
  partialActions: [],
  result: null,
  recovered: false,
};

export const CONTINUE_TAIL = 300;
const DISCARD = 'discard';

/** The message "Continue" sends when the backend has nothing saved: the end of what arrived. */
export function continueMessage(partial: string): string {
  const tail = partial.slice(-CONTINUE_TAIL);
  return (
    'Your last reply was cut off before it was finished. ' +
    (tail
      ? `It ended with:\n\n"""\n${tail}\n"""\n\nPlease continue from exactly there, without repeating it.`
      : 'Please answer my last message again.')
  );
}

interface SendOptions {
  conversationId: string | null;
  assistant?: string;
}

export function useChatStream({ onFinished }: { onFinished: (result: ChatResult) => void }) {
  const dispatch = useAppDispatch();
  const connection = useAppSelector((s) => s.connection);
  const [turn, setTurn] = useState<ChatTurn>(EMPTY);
  const abortRef = useRef<AbortController | null>(null);
  const bufferRef = useRef<FrameBuffer | null>(null);
  const lastRef = useRef<{ message: string; options: SendOptions } | null>(null);
  const finishedRef = useRef(onFinished);
  useEffect(() => {
    finishedRef.current = onFinished;
  }, [onFinished]);

  // Leaving the screen stops the reply (and the backend stops writing it).
  useEffect(
    () => () => {
      abortRef.current?.abort();
      bufferRef.current?.cancel();
    },
    [],
  );

  const send = useCallback(
    async (message: string, options: SendOptions) => {
      if (abortRef.current) return; // one reply at a time
      const controller = new AbortController();
      abortRef.current = controller;
      lastRef.current = { message, options };
      let pieces = 0;
      const buffer = frameBuffer((text) => setTurn((t) => ({ ...t, text, pieces })));
      bufferRef.current = buffer;
      setTurn({ ...EMPTY, phase: 'streaming', sent: message });

      const end = (phase: ChatPhase, problem: ApiProblem | null, result: ChatResult | null = null) => {
        buffer.flush();
        const text = buffer.text();
        abortRef.current = null;
        bufferRef.current = null;
        if (controller.signal.reason === DISCARD) {
          setTurn(EMPTY); // the user left this reply behind (New chat, another conversation)
          return;
        }
        setTurn((t) => ({ ...t, phase, problem, result, text, pieces }));
        if (result) finishedRef.current(result);
      };

      const { origin, token } = connection;
      if (!origin) {
        end('failed', { kind: 'unreachable', message: 'Not connected to a backend yet.' });
        return;
      }
      const body: Record<string, unknown> = { message };
      if (options.conversationId) body.conversation_id = options.conversationId;
      try {
        for await (const event of streamEvents(
          { origin, token },
          {
            path: `/api/v2/assistants/${encodeURIComponent(options.assistant ?? 'general')}/chat/stream`,
            method: 'POST',
            body,
            signal: controller.signal,
          },
        )) {
          if (event.event === 'chunk') {
            const data = JSON.parse(event.data) as { text: string };
            pieces += 1;
            buffer.push(data.text);
          } else if (event.event === 'done') {
            const data = JSON.parse(event.data) as { result?: ChatResult };
            end('idle', null, data.result ?? null);
            return;
          } else if (event.event === 'error') {
            const data = JSON.parse(event.data) as {
              code: string;
              message: string;
              details?: { tried?: FailedTry[]; actions?: ChatAction[] };
            };
            setTurn((t) => ({
              ...t,
              tried: data.details?.tried ?? [],
              partialActions: data.details?.actions ?? [],
            }));
            end('failed', {
              kind: data.code.startsWith('llm_') ? 'unavailable' : 'server',
              code: data.code,
              message: data.message,
            });
            return;
          }
        }
        // The stream ended without "done": the reply is not finished.
        end('dropped', {
          kind: 'unreachable',
          message: 'The connection ended before the reply was finished.',
        });
      } catch (caught) {
        const problem: ApiProblem = isApiProblem(caught)
          ? caught
          : { kind: 'unknown', message: 'Something went wrong while reading the reply.' };
        if (problem.kind === 'cancelled') end('stopped', null);
        else if (problem.kind === 'unreachable' && (pieces > 0 || problem.detail === 'stream cut'))
          end('dropped', problem);
        else end('failed', problem);
      }
    },
    [connection],
  );

  const stop = useCallback(() => abortRef.current?.abort(), []);

  const retry = useCallback(() => {
    const last = lastRef.current;
    if (last) void send(last.message, last.options);
  }, [send]);

  /**
   * Continue a stopped or cut reply. The backend may have finished and saved it after all (a cut
   * connection does not always stop the work in time): look first. If it did not, ask to continue.
   */
  const resume = useCallback(
    async (conversationId: string | null) => {
      const last = lastRef.current;
      if (!last) return;
      const id = conversationId ?? (await findConversation(dispatch, last.message));
      if (id) {
        const saved = await dispatch(
          chatApi.endpoints.getConversation.initiate(id, { forceRefetch: true, subscribe: false }),
        )
          .unwrap()
          .catch(() => null);
        const reply = saved?.messages.at(-1);
        if (saved && reply && finishedAfter(saved, last.message)) {
          setTurn({ ...EMPTY, recovered: true });
          finishedRef.current({
            conversation_id: id,
            message_id: reply.id,
            reply: reply.content,
            model: reply.data?.model ?? null,
            cost_usd: reply.data?.cost_usd ?? '0',
            fallback_used: Boolean(reply.data?.fallback_used),
            warnings: [],
            actions: [],
          });
          return;
        }
      }
      await send(continueMessage(turn.text), { ...last.options, conversationId: id });
    },
    [dispatch, send, turn.text],
  );

  /** Forget the reply on screen; one still being written is stopped first. */
  const clear = useCallback(() => {
    abortRef.current?.abort(DISCARD);
    setTurn(EMPTY);
  }, []);

  return { turn, send, stop, retry, resume, clear, busy: turn.phase === 'streaming' };
}

/** A new conversation that was cut before "done": find the one the backend made for it. */
async function findConversation(dispatch: AppDispatch, message: string): Promise<string | null> {
  const list = await dispatch(
    chatApi.endpoints.listConversations.initiate(undefined, { forceRefetch: true, subscribe: false }),
  )
    .unwrap()
    .catch(() => null);
  const newest = list?.[0];
  if (!newest) return null;
  const detail = await dispatch(
    chatApi.endpoints.getConversation.initiate(newest.id, { forceRefetch: true, subscribe: false }),
  )
    .unwrap()
    .catch(() => null);
  const users = detail?.messages.filter((m) => m.role === 'user') ?? [];
  return users.at(-1)?.content === message ? newest.id : null;
}

/** Did the backend save a reply to this message (the last two messages: it, then a reply)? */
function finishedAfter(conversation: ConversationDetail, message: string): boolean {
  const [question, reply] = conversation.messages.slice(-2);
  return reply?.role === 'assistant' && question?.role === 'user' && question.content === message;
}
