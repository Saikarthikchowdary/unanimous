/**
 * Our own Server-Sent Events reader (no library; EventSource cannot POST or send the token header).
 *
 * Bytes arrive in pieces that can cut anywhere: inside a line, inside an event, even inside one
 * character (an emoji is 4 bytes in UTF-8). So:
 *  1. bytes -> text with a streaming TextDecoder ({stream: true} keeps a cut character for the next piece);
 *  2. text -> lines, keeping an unfinished last line for the next piece;
 *  3. lines -> events at each blank line (the SSE rule). "data:" lines are joined with "\n".
 */
export interface SseEvent {
  event: string;
  data: string;
  id: string | null;
}

export class SseParser {
  private decoder = new TextDecoder('utf-8');
  private buffer = '';
  private event = '';
  private data: string[] = [];
  private id: string | null = null;
  /** the last id seen (for reconnecting with Last-Event-ID) */
  lastId: string | null = null;

  /** Feed raw bytes (or text, in tests); returns every event completed by them. */
  push(piece: Uint8Array | string): SseEvent[] {
    this.buffer += typeof piece === 'string' ? piece : this.decoder.decode(piece, { stream: true });
    const out: SseEvent[] = [];
    let start = 0;
    for (;;) {
      const nl = this.buffer.indexOf('\n', start);
      if (nl === -1) break;
      let line = this.buffer.slice(start, nl);
      if (line.endsWith('\r')) line = line.slice(0, -1);
      start = nl + 1;
      const done = this.line(line);
      if (done) out.push(done);
    }
    this.buffer = this.buffer.slice(start);
    return out;
  }

  /** The stream ended: anything half-received is NOT an event (it is dropped, never shown as finished). */
  end(): { leftover: boolean } {
    const leftover = this.buffer.length > 0 || this.data.length > 0;
    this.buffer = '';
    this.data = [];
    this.event = '';
    return { leftover };
  }

  private line(line: string): SseEvent | null {
    if (line === '') {
      if (!this.data.length && !this.event) return null;
      const ev = { event: this.event || 'message', data: this.data.join('\n'), id: this.id };
      if (this.id !== null) this.lastId = this.id;
      this.event = '';
      this.data = [];
      return ev;
    }
    if (line.startsWith(':')) return null; // a comment (keep-alive)
    const colon = line.indexOf(':');
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? '' : line.slice(colon + 1);
    if (value.startsWith(' ')) value = value.slice(1);
    if (field === 'data') this.data.push(value);
    else if (field === 'event') this.event = value;
    else if (field === 'id') this.id = value;
    return null;
  }
}
