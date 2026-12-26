/**
 * Money arrives as exact decimal text ("0.4213"), never as a float, so 0.1 + 0.2 problems cannot creep in.
 * We round it as text too: half up, to cents.
 */
export function formatUsd(decimal: string | null | undefined): string {
  if (decimal === null || decimal === undefined) return '—';
  const match = /^(-)?(\d+)(?:\.(\d+))?$/.exec(decimal.trim());
  if (!match) return '—';
  const [, minus = '', whole = '0', fraction = ''] = match;
  const padded = (fraction + '000').slice(0, 3);
  let cents = BigInt(whole) * 100n + BigInt(padded.slice(0, 2));
  if (Number(padded[2]) >= 5) cents += 1n;
  const isTiny = cents === 0n && /[1-9]/.test(fraction);
  if (isTiny) return minus ? '-<$0.01' : '<$0.01';
  const dollars = cents / 100n;
  const rest = (cents % 100n).toString().padStart(2, '0');
  const withCommas = dollars.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  return `${minus && cents !== 0n ? '-' : ''}$${withCommas}.${rest}`;
}
