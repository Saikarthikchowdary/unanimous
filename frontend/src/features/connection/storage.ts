/**
 * Where the connection details live (gap log U3):
 *  - the address in localStorage: not a secret, handy to keep;
 *  - the token in sessionStorage: kept while this browser tab is open (so a reload does not ask again),
 *    gone when the tab or browser closes, never sent automatically like a cookie, never in the URL.
 *    "Forget this token" removes it at once.
 */
const ADDRESS_KEY = 'lumi.backendAddress';
const TOKEN_KEY = 'lumi.token';

function safe<T>(action: () => T, fallback: T): T {
  try {
    return action();
  } catch {
    return fallback; // storage can be switched off in the browser; the app still works, it just asks again
  }
}

export const connectionStorage = {
  loadAddress: () => safe(() => localStorage.getItem(ADDRESS_KEY), null),
  saveAddress: (origin: string) => safe(() => localStorage.setItem(ADDRESS_KEY, origin), undefined),
  loadToken: () => safe(() => sessionStorage.getItem(TOKEN_KEY), null),
  saveToken: (token: string) => safe(() => sessionStorage.setItem(TOKEN_KEY, token), undefined),
  forgetToken: () => safe(() => sessionStorage.removeItem(TOKEN_KEY), undefined),
};
