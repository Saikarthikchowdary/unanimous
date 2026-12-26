/**
 * Ground rule: the app talks to the user's own backend and nothing else. Two checks:
 *  1. while the app runs (connect, shell, settings), every request it makes goes to the backend;
 *  2. no source file names an outside address the app could call, fetch fonts or scripts from, or send data to.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { screen } from '@testing-library/react';
import { renderApp } from './render';
import { seenUrls } from './server';
import { BACKEND, TOKEN } from './fixtures';

const ROOT = process.cwd(); // vitest runs from frontend/
const ALLOWED = /^https?:\/\/(127\.0\.0\.1|localhost|\[::1\])([:/]|$)|^http:\/\/www\.w3\.org\/2000\/svg$/;

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? files(path) : /\.(tsx?|scss|css|html)$/.test(name) ? [path] : [];
  });
}

describe('no outside requests', () => {
  it('only ever calls the backend while connecting and using the app', async () => {
    const { user } = renderApp('/connect', { connected: false });
    await user.click(await screen.findByLabelText(/api token/i));
    await user.paste(TOKEN);
    await user.click(screen.getByRole('button', { name: /^connect$/i }));
    await screen.findByText('Ask the general assistant'); // Chat is the first screen
    expect(seenUrls.length).toBeGreaterThan(2);
    for (const url of seenUrls) expect(new URL(url).origin).toBe(BACKEND);
  });

  it('no source file names an outside address', () => {
    const offenders: string[] = [];
    for (const file of [...files(join(ROOT, 'src')), join(ROOT, 'index.html')]) {
      // Test files are skipped: they name outside addresses on purpose, to prove they are refused.
      if (file.includes(join('src', 'test')) || /\.test\.tsx?$/.test(file)) continue;
      const text = readFileSync(file, 'utf8');
      for (const match of text.matchAll(
        /(https?:|['"(`]\s*)(\/\/[a-z0-9-]+(?:\.[a-z0-9-]+)*(?::\d+)?[^\s'"`)]*)/gi,
      )) {
        const url = match[1]?.startsWith('http') ? `${match[1]}${match[2]}` : `http:${match[2]}`;
        if (!ALLOWED.test(url)) offenders.push(`${file}: ${url}`);
      }
    }
    expect(offenders).toEqual([]);
  });
});
