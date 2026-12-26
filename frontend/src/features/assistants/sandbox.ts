/**
 * The presentation page is written by a model, so it is treated as untrusted. It is shown in an
 * <iframe sandbox="allow-scripts"> WITHOUT allow-same-origin: the browser gives it a unique, empty
 * origin, so it cannot read this app's storage, cookies, token or DOM, and it cannot call the API
 * with the app's credentials. A strict Content-Security-Policy is put first in its <head> as well,
 * so it cannot load anything from the network, submit forms or open the parent's links.
 */
export const SANDBOX = 'allow-scripts';

export const FRAME_CSP =
  "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; " +
  "script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'";

export function sandboxDoc(html: string): string {
  const meta = `<meta http-equiv="Content-Security-Policy" content="${FRAME_CSP}">`;
  if (/<head[^>]*>/i.test(html)) return html.replace(/<head[^>]*>/i, (head) => `${head}${meta}`);
  return `<!doctype html><html><head>${meta}</head><body>${html}</body></html>`;
}

/** Save the page as a file: made in the browser from the text we already have. */
export function downloadHtml(html: string, name: string): boolean {
  if (typeof URL.createObjectURL !== 'function') return false;
  const url = URL.createObjectURL(new Blob([html], { type: 'text/html' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  return true;
}
