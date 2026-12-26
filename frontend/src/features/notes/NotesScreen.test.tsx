import { screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { renderApp } from '../../test/render';
import { server } from '../../test/server';
import { BACKEND } from '../../test/fixtures';
import { changeElsewhere, db, seed } from '../../test/fakeRecords';
import { retryDelays } from '../records/useSaver';

beforeEach(() => {
  retryDelays.ms = [30, 30];
});

const PLAN = 'Window: Saturday 22:00-02:00\nFreeze writes at 21:30\nRollback: point dashboards back';

describe('Notes', () => {
  it('marks search matches and says the backend searched', async () => {
    seed('notes', { title: 'Alpha migration', body: 'the cutover window is Saturday night' });
    seed('notes', { title: 'Groceries', body: 'milk' });
    const { user } = renderApp('/notes');
    await user.type(await screen.findByRole('searchbox', { name: 'Search notes' }), 'cutover');
    expect(await screen.findByText(/1 result for "cutover" · searched by your backend/)).toBeInTheDocument();
    expect(screen.getByText('cutover', { selector: 'mark' })).toBeInTheDocument();
  });

  it('autosaves and shows that the change reached the backend', async () => {
    const note = seed('notes', { title: 'Train notes', body: 'Ask Ahmed' });
    const { user } = renderApp(`/notes/${note.id}`);
    const body = await screen.findByLabelText('Note text');
    await user.type(body, ' about testing');
    await waitFor(() => expect(db.notes.get(note.id)?.body).toBe('Ask Ahmed about testing'), {
      timeout: 3000,
    });
    expect(await screen.findByText(/saved just now/i)).toBeInTheDocument();
    expect(localStorage.getItem(`lumi.draft.note.${note.id}`)).toBeNull();
  });

  it("Meera's train: the save fails and retries while an older copy is saved elsewhere; she combines both", async () => {
    const note = seed('notes', { title: 'Alpha cutover plan', body: PLAN });
    let failed = 0;
    server.use(
      http.patch(
        `${BACKEND}/api/v2/notes/:id`,
        () => {
          failed++;
          if (failed === 1) changeElsewhere('notes', note.id, { body: PLAN.replace('02:00', '03:00') }); // the laptop saves meanwhile
          return HttpResponse.error();
        },
        { once: true },
      ),
    );
    const { user } = renderApp(`/notes/${note.id}`);
    const body = await screen.findByLabelText('Note text');
    await user.click(body);
    await user.keyboard('{Control>}{End}{/Control} and reopen writes');
    expect(
      await screen.findByText('This note changed somewhere else', {}, { timeout: 8000 }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/you edited version 1\. while you were editing, version 2 was saved/i),
    ).toBeInTheDocument();
    // Combine is ready once the version both edits started from has loaded
    const combine = await screen.findByRole('button', { name: 'Combine' }, { timeout: 4000 });
    await waitFor(() => expect(combine).toBeEnabled(), { timeout: 4000 });
    await user.click(combine);
    await waitFor(
      () =>
        expect(db.notes.get(note.id)?.body).toBe(
          'Window: Saturday 22:00-03:00\nFreeze writes at 21:30\nRollback: point dashboards back and reopen writes',
        ),
      { timeout: 8000 },
    );
    expect(db.notes.get(note.id)?.version).toBe(3);
  });

  it('after three failed tries it says "Not saved", keeps the text, and Try again works', async () => {
    const note = seed('notes', { title: 'Offline', body: 'one' });
    server.use(http.patch(`${BACKEND}/api/v2/notes/:id`, () => HttpResponse.error()));
    const { user } = renderApp(`/notes/${note.id}`);
    await user.type(await screen.findByLabelText('Note text'), ' two');
    expect(await screen.findByText('Not saved', {}, { timeout: 4000 })).toBeInTheDocument();
    expect(screen.getByLabelText('Note text')).toHaveValue('one two');
    expect(JSON.parse(localStorage.getItem(`lumi.draft.note.${note.id}`) ?? '{}').values.body).toBe(
      'one two',
    );
    server.resetHandlers();
    await user.click(screen.getByRole('button', { name: 'Try again' }));
    await waitFor(() => expect(db.notes.get(note.id)?.body).toBe('one two'));
  });

  it('history: compares two versions and restores one as a new version', async () => {
    const note = seed('notes', { title: 'Plan', body: 'step one\nstep two' });
    changeElsewhere('notes', note.id, { body: 'step one\nstep 2\nstep three' });
    const { user } = renderApp(`/notes/${note.id}/history`);
    expect(await screen.findByText('Note history')).toBeInTheDocument();
    expect(screen.getByText(/\+2 added/)).toBeInTheDocument();
    expect(screen.getByText(/−1 removed/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Restore v1' }));
    expect(await screen.findByText('Restored version 1 as version 3.')).toBeInTheDocument();
    expect(db.notes.get(note.id)?.body).toBe('step one\nstep two');
    expect(db.history.get(note.id)).toHaveLength(3);
  });

  it('the trash lists deleted notes and brings them back', async () => {
    const note = seed('notes', { title: 'Old pricing ideas' });
    changeElsewhere('notes', note.id, { deleted_at: '2026-03-01T10:00:00Z' });
    const { user } = renderApp('/notes?tab=trash');
    expect(await screen.findByText('Old pricing ideas')).toBeInTheDocument();
    expect(screen.getByText(/removed for good after 30 days/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Restore' }));
    await waitFor(() => expect(db.notes.get(note.id)?.deleted_at).toBeNull());
  });
});
