import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { seenUrls, server } from './server';

// Any request the pretend backend does not know about fails the test: nothing can slip out to the internet.
beforeAll(() => server.listen({ onUnhandledFrame: 'error' }));
afterEach(() => {
  cleanup();
  server.resetHandlers();
  seenUrls.length = 0;
  localStorage.clear();
  sessionStorage.clear();
  document.documentElement.className = '';
});
afterAll(() => server.close());
