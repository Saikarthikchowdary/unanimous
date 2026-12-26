import { describe, expect, it } from 'vitest';
import { frameBuffer } from './frameBuffer';
import { SseParser } from './sse';

describe('SseParser', () => {
  it('reads events split anywhere, even inside a character', () => {
    const text =
      'event: chunk\ndata: {"text":"नमस्ते 東京 🎉"}\nid: 7\n\n: heartbeat\n\nevent: done\r\ndata: {}\r\n\r\n';
    const bytes = new TextEncoder().encode(text);
    const parser = new SseParser();
    const events = [];
    for (let i = 0; i < bytes.length; i += 3) events.push(...parser.push(bytes.slice(i, i + 3)));
    expect(events.map((e) => e.event)).toEqual(['chunk', 'done']);
    expect(JSON.parse(events[0]!.data)).toEqual({ text: 'नमस्ते 東京 🎉' });
    expect(events[0]!.id).toBe('7');
    expect(parser.end().leftover).toBe(false);
  });

  it('joins multi-line data and drops a half-received event at the end', () => {
    const parser = new SseParser();
    expect(parser.push('data: one\ndata: two\n\nevent: chunk\ndata: half')).toEqual([
      expect.objectContaining({ event: 'message', data: 'one\ntwo' }),
    ]);
    expect(parser.end().leftover).toBe(true);
  });
});

describe('frameBuffer', () => {
  it('shows many pieces once per frame, and everything on flush', () => {
    const frames: (() => void)[] = [];
    const shown: string[] = [];
    const buffer = frameBuffer(
      (t) => shown.push(t),
      (run) => {
        frames.push(run);
        return () => undefined;
      },
    );
    for (let i = 0; i < 500; i++) buffer.push('x');
    expect(frames).toHaveLength(1); // one frame asked for, not 500 updates
    frames[0]!();
    expect(shown).toEqual(['x'.repeat(500)]);
    buffer.push('y');
    buffer.flush();
    expect(shown.at(-1)).toBe('x'.repeat(500) + 'y');
    expect(shown).toHaveLength(2);
  });
});
