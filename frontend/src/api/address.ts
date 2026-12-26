/**
 * The backend address the user types: "127.0.0.1:8765", "localhost:8765" or "http://127.0.0.1:8765".
 * Only addresses on this computer are accepted (ground rule: local only).
 */
const LOCAL_HOSTS = new Set(['127.0.0.1', 'localhost', '[::1]']);

export type AddressCheck = { ok: true; origin: string } | { ok: false; problem: string };

export function normaliseAddress(input: string): AddressCheck {
  const text = input.trim();
  if (!text) return { ok: false, problem: 'Enter the backend address, for example 127.0.0.1:8765.' };
  const withScheme = /^[a-z]+:\/\//i.test(text) ? text : `http://${text}`;
  let url: URL;
  try {
    url = new URL(withScheme);
  } catch {
    return { ok: false, problem: 'That is not an address. Use the form 127.0.0.1:8765.' };
  }
  if (url.protocol !== 'http:' && url.protocol !== 'https:') {
    return {
      ok: false,
      problem: 'Use an address that starts with http://, for example http://127.0.0.1:8765.',
    };
  }
  if (!LOCAL_HOSTS.has(url.hostname)) {
    return {
      ok: false,
      problem: `Lumi only connects to a backend on this computer (127.0.0.1 or localhost), not "${url.hostname}".`,
    };
  }
  if (url.username || url.password || url.search || url.hash || (url.pathname && url.pathname !== '/')) {
    return {
      ok: false,
      problem: 'Enter only the address and port, without a path, for example 127.0.0.1:8765.',
    };
  }
  if (!url.port && !/:\d+\/?$/.test(text)) {
    return { ok: false, problem: 'Add the port, for example 127.0.0.1:8765.' };
  }
  return { ok: true, origin: url.origin };
}

/** For messages: "127.0.0.1:8765" rather than "http://127.0.0.1:8765". */
export function displayAddress(origin: string): string {
  return origin.replace(/^https?:\/\//, '');
}

export function isLocalOrigin(origin: string): boolean {
  try {
    const url = new URL(origin);
    return LOCAL_HOSTS.has(url.hostname) && (url.protocol === 'http:' || url.protocol === 'https:');
  } catch {
    return false;
  }
}
