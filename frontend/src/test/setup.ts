import '@testing-library/jest-dom/vitest';
import { cleanup, configure } from '@testing-library/react';
import { seenUrls, server } from './server';
import { db } from './fakeRecords';
import { cal } from './fakeCalendar';
import { bg } from './fakeJobs';
import { llm } from './fakeLlm';
import { kb } from './fakeKnowledge';
import { wf } from './fakeWorkflows';
import { tr } from './fakeTrust';

// Screens load lazily; give them time on a busy machine.
configure({ asyncUtilTimeout: 3000 });

// Saving a file (export, download) makes a blob: URL. jsdom has none of its own, and Node's cannot read
// jsdom's Blob, so tests get a stand-in that only names the blob.
URL.createObjectURL = () => 'blob:test';
URL.revokeObjectURL = () => undefined;
HTMLAnchorElement.prototype.click = function click() {};

// Any request the pretend backend does not know about fails the test: nothing can slip out to the internet.
beforeAll(() => server.listen({ onUnhandledFrame: 'error' }));
afterEach(() => {
  cleanup();
  server.resetHandlers();
  seenUrls.length = 0;
  db.reset();
  cal.reset();
  bg.reset();
  llm.reset();
  kb.reset();
  wf.reset();
  tr.reset();
  localStorage.clear();
  sessionStorage.clear();
  document.documentElement.className = '';
});
afterAll(() => server.close());
