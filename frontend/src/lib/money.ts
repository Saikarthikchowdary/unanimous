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

// ---------- exact sums (UI M5) ----------
// Costs are added as whole numbers of 10^-12 dollars (BigInt), so a total is exactly the sum of its parts.

const SCALE = 12;

function toUnits(decimal: string): bigint | null {
  const match = /^(-)?(\d+)(?:\.(\d+))?$/.exec(decimal.trim());
  if (!match) return null;
  const [, minus = '', whole = '0', fraction = ''] = match;
  if (fraction.length > SCALE) return null;
  const units = BigInt(whole + fraction.padEnd(SCALE, '0'));
  return minus ? -units : units;
}

function fromUnits(units: bigint): string {
  const minus = units < 0n ? '-' : '';
  const text = (units < 0n ? -units : units).toString().padStart(SCALE + 1, '0');
  const whole = text.slice(0, -SCALE);
  const fraction = text.slice(-SCALE).replace(/0+$/, '');
  return `${minus}${whole}${fraction ? `.${fraction}` : ''}`;
}

/** The exact sum of decimal texts ("0.003232" + "0.001778" = "0.00501"). Bad input gives null. */
export function sumUsd(values: (string | null | undefined)[]): string | null {
  let total = 0n;
  for (const v of values) {
    const units = toUnits(v ?? '0');
    if (units === null) return null;
    total += units;
  }
  return fromUnits(total);
}

/** "$0.00501": every digit the backend gave, at least two decimals, never rounded. */
export function formatUsdExact(decimal: string | null | undefined): string {
  if (decimal === null || decimal === undefined) return '—';
  const units = toUnits(decimal);
  if (units === null) return '—';
  const [whole = '0', fraction = ''] = fromUnits(units < 0n ? -units : units).split('.');
  const withCommas = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  return `${units < 0n ? '-' : ''}$${withCommas}.${fraction.padEnd(2, '0')}`;
}
