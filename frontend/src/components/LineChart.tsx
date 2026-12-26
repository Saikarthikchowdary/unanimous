/**
 * A small line chart drawn by hand in SVG (used for cost per day and the quality score). The same
 * numbers are also in a table that only screen readers see, so nothing is shown only as a picture.
 */
import styles from './LineChart.module.scss';

export interface ChartPoint {
  key: string;
  /** under the point, e.g. "Mon" or "Run 3" */
  label: string;
  value: number;
  /** the value as words for the table, e.g. "$0.42" or "78 of 100" */
  shown: string;
}

export function LineChart({ points, label, max }: { points: ChartPoint[]; label: string; max?: number }) {
  const top = Math.max(max ?? 0, ...points.map((p) => p.value), 0.000001);
  const w = 420;
  const h = 140;
  const last = Math.max(points.length - 1, 1);
  const x = (i: number) => (points.length === 1 ? w / 2 : 20 + (i * (w - 40)) / last);
  const y = (v: number) => h - 24 - (v / top) * (h - 44);
  return (
    <>
      <svg viewBox={`0 0 ${w} ${h}`} className={styles.chart} aria-hidden="true">
        <polyline
          fill="none"
          stroke="var(--primary)"
          strokeWidth="2"
          points={points.map((p, i) => `${x(i)},${y(p.value)}`).join(' ')}
        />
        {points.map((p, i) => (
          <g key={p.key}>
            <circle
              cx={x(i)}
              cy={y(p.value)}
              r="3.5"
              fill="var(--bg-surface)"
              stroke="var(--primary)"
              strokeWidth="2"
            />
            <text x={x(i)} y={h - 6} textAnchor="middle" fontSize="10" fill="var(--text-3)">
              {p.label}
            </text>
          </g>
        ))}
      </svg>
      <table className={styles.srOnly} aria-label={label}>
        <tbody>
          {points.map((p) => (
            <tr key={p.key}>
              <td>{p.label}</td>
              <td>{p.shown}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
