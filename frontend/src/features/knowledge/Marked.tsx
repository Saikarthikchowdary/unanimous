/** Renders text with its marks (lib/marking.ts): level 1 = the matching sentence, level 2 = the exact words. */
import { matchStarts, type Piece } from '../../lib/marking';
import styles from './Knowledge.module.scss';

export function Marked({ pieces, onlyStrong = false }: { pieces: Piece[]; onlyStrong?: boolean }) {
  const starts = matchStarts(pieces);
  return (
    <>
      {pieces.map((p, i) => {
        if (p.level === 0 || (onlyStrong && p.level === 1)) return <span key={i}>{p.text}</span>;
        return (
          <mark key={i} className={p.level === 2 ? styles.mark2 : styles.mark1} data-match={starts[i]}>
            {p.text}
          </mark>
        );
      })}
    </>
  );
}
