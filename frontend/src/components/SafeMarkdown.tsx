/**
 * Shows text we do not control (model answers) as Markdown, safely.
 *
 * - Raw HTML in the text is never turned into elements (react-markdown drops it), so a <script>,
 *   an onclick or an <iframe> cannot run.
 * - Links: only http(s) and mailto open (in a new tab, without telling the site where you came from),
 *   plus paths inside this app. Anything else (javascript:, data:, file:, vbscript:...) is shown as
 *   "link blocked". A link whose words hide where it goes shows the real address next to it.
 * - Images are not loaded: loading one would contact the internet. Their description is shown.
 */
import { createContext, useContext, type AnchorHTMLAttributes, type ReactNode } from 'react';
import Markdown, { type Components } from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Link } from 'react-router';
import { judgeLink } from '../lib/links';
import styles from './SafeMarkdown.module.scss';

function textOf(node: ReactNode): string {
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(textOf).join('');
  return '';
}

function SafeLink({ href, children }: AnchorHTMLAttributes<HTMLAnchorElement>) {
  const verdict = judgeLink(href);
  if (verdict.kind === 'blocked') {
    return (
      <span className={styles.blocked} title="Only web and email links can be opened">
        {children} <span className={styles.chip}>link blocked: this type of link is not allowed</span>
      </span>
    );
  }
  if (verdict.kind === 'app') return <Link to={verdict.path}>{children}</Link>;
  const words = textOf(children).trim();
  const hidden = words !== '' && !words.includes(verdict.host) && words !== href;
  return (
    <>
      <a href={href} target="_blank" rel="noopener noreferrer nofollow" referrerPolicy="no-referrer">
        {children}
      </a>
      {hidden ? <span className={styles.host}> ({verdict.host})</span> : null}
    </>
  );
}

const COMPONENTS: Components = {
  a: ({ href, children }) => <SafeLink href={href}>{children}</SafeLink>,
  img: ({ alt }) => <span className={styles.chip}>image not loaded{alt ? `: ${alt}` : ''}</span>,
  table: ({ children }) => (
    <div className={styles.tableWrap}>
      <table>{children}</table>
    </div>
  ),
};

/** Keep every link as it was written; SafeLink decides what may open. */
const keepUrl = (url: string) => url;

const CITATION = /\[S(\d+)\]/g;

/**
 * The citation target lives in a context so the link component below is the same function on every
 * render: a new function each time would make React rebuild every link (losing focus, and a click
 * could land on a link that was just replaced).
 */
const CiteContext = createContext<((n: number) => string) | null>(null);

function CiteOrLink({ href, children }: AnchorHTMLAttributes<HTMLAnchorElement>) {
  const citeHref = useContext(CiteContext);
  const n = citeHref && href?.startsWith('cite:') ? Number(href.slice(5)) : NaN;
  if (citeHref && Number.isInteger(n) && n > 0) {
    return (
      <Link to={citeHref(n)} className={styles.cite} aria-label={`Source ${n}`}>
        {n}
      </Link>
    );
  }
  return <SafeLink href={href}>{children}</SafeLink>;
}

const CITE_COMPONENTS: Components = {
  ...COMPONENTS,
  a: ({ href, children }) => <CiteOrLink href={href}>{children}</CiteOrLink>,
};

/**
 * cite (UI M6): answers about documents cite "[S1]". With cite given, each becomes a numbered chip
 * that opens that source inside the app (cite.href). Without it, "[S1]" stays plain text.
 */
export function SafeMarkdown({ text, cite }: { text: string; cite?: { href: (n: number) => string } }) {
  const shown = cite ? text.replace(CITATION, (_m, n: string) => `[S${n}](cite:${n})`) : text;
  return (
    <CiteContext.Provider value={cite?.href ?? null}>
      <div className={styles.md}>
        <Markdown
          remarkPlugins={[remarkGfm]}
          components={cite ? CITE_COMPONENTS : COMPONENTS}
          urlTransform={keepUrl}
          skipHtml
        >
          {shown}
        </Markdown>
      </div>
    </CiteContext.Provider>
  );
}
