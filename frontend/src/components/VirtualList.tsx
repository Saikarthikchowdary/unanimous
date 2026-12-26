import { useEffect, useRef, useState, type ReactNode } from 'react';
import styles from './VirtualList.module.scss';

interface VirtualListProps<T> {
  items: T[];
  /** every row has this height in px; that is what makes windowing simple and exact */
  rowHeight: number;
  getKey: (item: T) => string;
  renderRow: (item: T, index: number) => ReactNode;
  label: string;
  /** all matching items, if known (for screen readers: "row 12 of 4,000") */
  total?: number;
  /** called when the user scrolls near the end of what is loaded */
  onEndReached?: () => void;
  footer?: ReactNode;
}

const OVERSCAN = 6;
const FALLBACK_HEIGHT = 640; // before the browser has measured (and in tests, which have no layout)

/**
 * A windowed list, written by hand: only the rows in view (plus a few) are in the page, so thousands of
 * items scroll smoothly. Rows are absolutely placed inside a spacer as tall as all rows together.
 */
export function VirtualList<T>({
  items,
  rowHeight,
  getKey,
  renderRow,
  label,
  total,
  onEndReached,
  footer,
}: VirtualListProps<T>) {
  const box = useRef<HTMLDivElement>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [height, setHeight] = useState(FALLBACK_HEIGHT);

  useEffect(() => {
    const element = box.current;
    if (!element || typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(() => setHeight(element.clientHeight || FALLBACK_HEIGHT));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const first = Math.max(0, Math.floor(scrollTop / rowHeight) - OVERSCAN);
  const last = Math.min(items.length, Math.ceil((scrollTop + height) / rowHeight) + OVERSCAN);

  useEffect(() => {
    if (onEndReached && items.length > 0 && last >= items.length - OVERSCAN) onEndReached();
  }, [last, items.length, onEndReached]);

  const rows = [];
  for (let index = first; index < last; index++) {
    const item = items[index] as T;
    rows.push(
      <div
        key={getKey(item)}
        role="listitem"
        aria-posinset={index + 1}
        aria-setsize={total ?? items.length}
        className={styles.row}
        style={{ top: index * rowHeight, height: rowHeight }}
      >
        {renderRow(item, index)}
      </div>,
    );
  }

  return (
    <div
      ref={box}
      className={styles.viewport}
      onScroll={(event) => setScrollTop(event.currentTarget.scrollTop)}
    >
      <div
        role="list"
        aria-label={label}
        className={styles.spacer}
        style={{ height: items.length * rowHeight }}
      >
        {rows}
      </div>
      {footer}
    </div>
  );
}
