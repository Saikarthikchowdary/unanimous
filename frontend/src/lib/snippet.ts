/** A short piece of a long text, starting a little before the first word searched for. */
export function snippet(text: string, query: string, length = 140): string {
  const flat = text.replace(/\s+/g, ' ').trim();
  const word = query.trim().split(/\s+/)[0]?.toLowerCase();
  const at = word ? flat.toLowerCase().indexOf(word) : -1;
  if (at < 40) return flat.length > length ? `${flat.slice(0, length)}…` : flat;
  const start = at - 30;
  return `…${flat.slice(start, start + length)}${start + length < flat.length ? '…' : ''}`;
}
