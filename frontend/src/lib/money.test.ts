import { formatUsd, formatUsdExact, sumUsd } from './money';

describe('formatUsd', () => {
  it('rounds exact decimal text to cents, half up', () => {
    expect(formatUsd('0.4213')).toBe('$0.42');
    expect(formatUsd('0.425')).toBe('$0.43');
    expect(formatUsd('0.995')).toBe('$1.00');
    expect(formatUsd('1234.5')).toBe('$1,234.50');
    expect(formatUsd('0')).toBe('$0.00');
  });
  it('shows tiny non-zero amounts honestly', () => {
    expect(formatUsd('0.0004')).toBe('<$0.01');
  });
  it('does not invent numbers from bad input', () => {
    expect(formatUsd('abc')).toBe('—');
    expect(formatUsd(null)).toBe('—');
  });
});

describe('exact sums', () => {
  it('adds costs exactly, with no float error', () => {
    expect(sumUsd(['0.1', '0.2'])).toBe('0.3');
    expect(sumUsd(['0', '0.003232', '0.001778'])).toBe('0.00501');
    expect(sumUsd([])).toBe('0');
    expect(sumUsd(['x'])).toBeNull();
  });
  it('shows every digit', () => {
    expect(formatUsdExact('0.00501')).toBe('$0.00501');
    expect(formatUsdExact('0')).toBe('$0.00');
    expect(formatUsdExact('1234.5')).toBe('$1,234.50');
  });
});
