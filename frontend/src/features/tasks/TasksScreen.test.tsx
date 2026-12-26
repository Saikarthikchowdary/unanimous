import { screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { renderApp } from '../../test/render';
import { seenUrls, server } from '../../test/server';
import { BACKEND } from '../../test/fixtures';
import { changeElsewhere, db, seed } from '../../test/fakeRecords';
import { retryDelays } from '../records/useSaver';

beforeEach(() => {
  retryDelays.ms = [20, 20];
});

describe('Tasks', () => {
  it('lists tasks from the backend, and the backend does the searching', async () => {
    seed('tasks', { title: 'Send Alpha budget to Rohan', priority: 'high', project_id: 'p1' });
    seed('tasks', { title: 'Book flight to Zurich' });
    const { user } = renderApp('/tasks');
    expect(await screen.findByText('Send Alpha budget to Rohan')).toBeInTheDocument();
    expect(within(screen.getByRole('list', { name: 'Tasks' })).getByText('Alpha')).toBeInTheDocument();
    await user.type(screen.getByRole('searchbox', { name: 'Search tasks' }), 'zurich');
    await waitFor(() => expect(screen.queryByText('Send Alpha budget to Rohan')).not.toBeInTheDocument());
    expect(seenUrls.some((u) => new URL(u).searchParams.get('q') === 'zurich')).toBe(true);
  });

  it('stays light with thousands of tasks: only the rows in view are in the page', async () => {
    for (let i = 0; i < 3000; i++) seed('tasks', { title: `Task ${String(i).padStart(4, '0')}` });
    renderApp('/tasks?view=all');
    const list = await screen.findByRole('list', { name: 'Tasks' });
    const rows = within(list).getAllByRole('listitem');
    expect(rows.length).toBeLessThan(40);
    expect(rows[0]).toHaveAttribute('aria-setsize', '3000');
    expect(screen.getByText(/showing 50 of 3000/i)).toBeInTheDocument();
  });

  it('checks the input before sending anything', async () => {
    const { user } = renderApp('/tasks/new');
    await user.click(await screen.findByRole('button', { name: 'Save' }));
    expect(await screen.findByText('Give the task a title.')).toBeInTheDocument();
    await user.type(screen.getByLabelText(/^title/i), 'Write report');
    await user.click(screen.getByPlaceholderText('Add details…'));
    await user.paste('x'.repeat(2001));
    await user.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText(/limited to 2000 characters/i)).toBeInTheDocument();
    expect(db.writes).toBe(0);
  });

  it('a retried save never makes a duplicate, even when the first try did reach the backend', async () => {
    // The first try is saved, but the answer is lost on the way back (weak signal).
    server.use(
      http.post(
        `${BACKEND}/api/v2/tasks`,
        async ({ request }) => {
          const body = await request.json();
          const record = seed('tasks', body as Record<string, unknown>);
          db.writes++;
          const key = request.headers.get('Idempotency-Key');
          db.keys.set(`${key}|POST /api/v2/tasks ${JSON.stringify(body)}`, { status: 201, body: record });
          return HttpResponse.error();
        },
        { once: true },
      ),
    );
    const { user } = renderApp('/tasks/new');
    await user.type(await screen.findByLabelText(/^title/i), 'Pay the invoice');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText('Task created.')).toBeInTheDocument();
    expect(db.writes).toBe(1);
    expect([...db.tasks.values()].filter((t) => t.title === 'Pay the invoice')).toHaveLength(1);
  });

  it('when someone else changed the same field: shows both, and "Take theirs" loads theirs', async () => {
    const task = seed('tasks', { title: 'Old title' });
    const { user } = renderApp(`/tasks/${task.id}`);
    const title = await screen.findByLabelText(/^title/i);
    changeElsewhere('tasks', task.id, { title: 'Their title' });
    await user.clear(title);
    await user.type(title, 'My title');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText('This task changed somewhere else')).toBeInTheDocument();
    expect(screen.getByText(/you edited version 1/i)).toBeInTheDocument();
    await user.click(await screen.findByRole('button', { name: 'Take theirs' }));
    expect(screen.getByLabelText(/^title/i)).toHaveValue('Their title');
    expect(db.tasks.get(task.id)?.title).toBe('Their title');
  });

  it('a change to a different field is merged without bothering the user', async () => {
    const task = seed('tasks', { title: 'Report' });
    const { user } = renderApp(`/tasks/${task.id}`);
    await screen.findByLabelText(/^title/i);
    changeElsewhere('tasks', task.id, { priority: 'urgent' });
    await user.click(screen.getByPlaceholderText('Add details…'));
    await user.paste('with charts');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(db.tasks.get(task.id)?.notes).toBe('with charts'));
    expect(db.tasks.get(task.id)?.priority).toBe('urgent');
    expect(screen.queryByText(/changed somewhere else/)).not.toBeInTheDocument();
  });

  it('delete goes to the trash, and Undo brings it back', async () => {
    const task = seed('tasks', { title: 'Call dentist' });
    const { user } = renderApp(`/tasks/${task.id}`);
    await user.click(await screen.findByRole('button', { name: 'Move to trash' }));
    expect(await screen.findByText(/moved to the trash/)).toBeInTheDocument();
    expect(db.tasks.get(task.id)?.deleted_at).not.toBeNull();
    await user.click(screen.getByRole('button', { name: 'Undo' }));
    await waitFor(() => expect(db.tasks.get(task.id)?.deleted_at).toBeNull());
  });
});
