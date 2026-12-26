/**
 * Collects many small pieces of text and hands them to the screen at most once per frame.
 *
 * A reply can arrive as hundreds of tiny pieces a second. Updating React for each one would keep
 * the page busy and make typing and buttons lag. Here every piece is appended to a string at once
 * (cheap), and the screen is told about it on the next animation frame (about 60 times a second at
 * most), however many pieces came in between.
 */
export interface FrameBuffer {
  push(text: string): void;
  /** everything received so far (also what has not been shown yet) */
  text(): string;
  /** show what is pending now (e.g. when the stream ends) */
  flush(): void;
  cancel(): void;
}

type Schedule = (run: () => void) => () => void;

const animationFrame: Schedule = (run) => {
  if (typeof requestAnimationFrame === 'function') {
    const id = requestAnimationFrame(run);
    return () => cancelAnimationFrame(id);
  }
  const id = setTimeout(run, 16);
  return () => clearTimeout(id);
};

export function frameBuffer(show: (text: string) => void, schedule: Schedule = animationFrame): FrameBuffer {
  let all = '';
  let shown = -1;
  let pending: (() => void) | null = null;
  const run = () => {
    pending = null;
    if (shown !== all.length) {
      shown = all.length;
      show(all);
    }
  };
  return {
    push(text) {
      all += text;
      if (!pending) pending = schedule(run);
    },
    text: () => all,
    flush() {
      pending?.();
      run();
    },
    cancel() {
      pending?.();
      pending = null;
    },
  };
}
