import { friendlyDay, fromLocalInput, toLocalInput, startOfDay } from './tz';

describe('time zone helpers', () => {
  it('turns wall time in Kolkata into UTC and back', () => {
    expect(fromLocalInput('2026-03-12T17:00', 'Asia/Kolkata')).toBe('2026-03-12T11:30:00.000Z');
    expect(toLocalInput('2026-03-12T11:30:00Z', 'Asia/Kolkata')).toBe('2026-03-12T17:00');
  });
  it('handles a daylight-saving change (Zurich, last Sunday of March)', () => {
    expect(fromLocalInput('2026-03-28T12:00', 'Europe/Zurich')).toBe('2026-03-28T11:00:00.000Z');
    expect(fromLocalInput('2026-03-30T12:00', 'Europe/Zurich')).toBe('2026-03-30T10:00:00.000Z');
  });
  it('knows which day "today" is in the zone, not in the browser', () => {
    const now = Date.parse('2026-03-02T20:00:00Z'); // already 3 March in Kolkata
    expect(startOfDay(now, 'Asia/Kolkata')).toBe('2026-03-02T18:30:00.000Z');
    expect(friendlyDay('2026-03-03T11:30:00Z', 'Asia/Kolkata', now)).toBe('Today');
    expect(friendlyDay('2026-03-04T11:30:00Z', 'Asia/Kolkata', now)).toBe('Tomorrow');
  });
});
