import { formatUsd } from './money';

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
