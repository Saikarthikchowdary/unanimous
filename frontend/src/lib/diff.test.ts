import { countChanges, diffLines, merge3 } from './diff';

describe('diffLines', () => {
  it('marks added and removed lines', () => {
    const lines = diffLines('a\nb\nc', 'a\nB\nc\nd');
    expect(lines.map((l) => `${l.type}:${l.text}`)).toEqual(['same:a', 'del:b', 'add:B', 'same:c', 'add:d']);
    expect(countChanges(lines)).toEqual({ added: 2, removed: 1 });
  });
});

describe('merge3 (Meera on the train)', () => {
  const base = 'Window: 22:00-02:00\nFreeze at 21:30\nRollback: point dashboards back';
  it('keeps both changes when they touch different lines', () => {
    const mine = 'Window: 22:00-02:00\nFreeze at 21:30\nRollback: point dashboards back and reopen writes';
    const theirs = 'Window: 22:00-03:00\nFreeze at 21:30\nRollback: point dashboards back';
    expect(merge3(base, mine, theirs)).toEqual({
      text: 'Window: 22:00-03:00\nFreeze at 21:30\nRollback: point dashboards back and reopen writes',
      clashes: 0,
    });
  });
  it('keeps both versions, marked, when the same line was changed', () => {
    const result = merge3(base, base.replace('21:30', '21:00'), base.replace('21:30', '21:45'));
    expect(result.clashes).toBe(1);
    expect(result.text).toContain('Freeze at 21:45\n=======\nFreeze at 21:00');
  });
  it('the same change on both sides is not a clash', () => {
    const both = base.replace('21:30', '21:00');
    expect(merge3(base, both, both)).toEqual({ text: both, clashes: 0 });
  });
});
