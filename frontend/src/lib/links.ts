/** Which links in text we do not control may open (see components/SafeMarkdown.tsx). */
export type LinkVerdict =
  { kind: 'web' | 'mail'; host: string } | { kind: 'app'; path: string } | { kind: 'blocked' };

export function judgeLink(href: string | undefined): LinkVerdict {
  const value = (href ?? '').trim();
  if (value.startsWith('/') && !value.startsWith('//')) return { kind: 'app', path: value };
  try {
    const url = new URL(value);
    if (url.protocol === 'http:' || url.protocol === 'https:') return { kind: 'web', host: url.host };
    if (url.protocol === 'mailto:') return { kind: 'mail', host: url.pathname };
  } catch {
    /* not a full address */
  }
  return { kind: 'blocked' };
}
