import { screen, waitFor, within } from '@testing-library/react';
import { cal } from '../../test/fakeCalendar';
import { bg, seedJob, seedKind, seedReminder } from '../../test/fakeJobs';
import { renderApp } from '../../test/render';

const ago = (ms: number) => new Date(Date.now() - ms).toISOString();
const soon = (ms: number) => new Date(Date.now() + ms).toISOString();

function seedQueue() {
  seedKind({ kind: 'import.calendar', description: 'import a .ics file', priority: 90 });
  seedKind({
    kind: 'reminder.fire',
    description: 'show a reminder',
    priority: 10,
    missed_once: 'run_late',
    missed_repeating: 'merge',
  });
  seedKind({ kind: 'maintenance.daily', description: 'apply the retention rules', missed_once: 'drop' });
  const running = seedJob({
    kind: 'import.calendar',
    status: 'running',
    priority: 90,
    attempts: 1,
    started_at: ago(60_000),
    progress: { done: 25, total: 100, message: 'event 25 of 100' },
  });
  const retrying = seedJob({
    kind: 'reminder.fire',
    status: 'queued',
    priority: 10,
    attempts: 1,
    max_attempts: 5,
    run_at: soon(40_000),
    last_error: 'notification service did not answer',
  });
  const dead = seedJob({
    kind: 'maintenance.daily',
    status: 'dead',
    attempts: 5,
    max_attempts: 5,
    last_error: 'disk is full',
    attempt_log: [
      {
        attempt: 5,
        started_at: ago(5_000),
        finished_at: ago(4_000),
        outcome: 'error',
        error: 'disk is full',
        duration_ms: 1000,
      },
    ],
  });
  const waiting = seedJob({ kind: 'import.calendar', status: 'queued', priority: 90 });
  return { running, retrying, dead, waiting };
}

const rowOf = (id: number) => screen.getByRole('cell', { name: `#${id}` }).closest('tr') as HTMLElement;

describe('Jobs', () => {
  it('shows priority, tries, why a job failed, and the time left; cancel and retry work', async () => {
    const { running, retrying, dead, waiting } = seedQueue();
    const { user } = renderApp('/jobs');
    await screen.findByRole('table', { name: 'Background jobs' });

    const r = within(rowOf(running.id));
    expect(r.getByText('Running')).toBeInTheDocument();
    expect(r.getByText('Low')).toBeInTheDocument();
    expect(r.getByRole('progressbar', { name: `Job ${running.id} progress` })).toHaveAttribute(
      'aria-valuenow',
      '25',
    );
    expect(r.getByText(/about 3 min left/)).toBeInTheDocument(); // 25 % in a minute: 3 more minutes

    const t = within(rowOf(retrying.id));
    expect(t.getByText('High')).toBeInTheDocument();
    expect(t.getByText('Retrying')).toBeInTheDocument();
    expect(t.getByText('1 of 5')).toBeInTheDocument();
    expect(t.getByText(/Next try in \d+ s · waits 30 s, 60 s, 120 s/)).toBeInTheDocument();
    expect(t.getByText('Why: notification service did not answer')).toBeInTheDocument();

    const d = within(rowOf(dead.id));
    expect(d.getByText('Gave up after 5 tries. Moved to the dead list.')).toBeInTheDocument();
    expect(d.getByText('Why: disk is full')).toBeInTheDocument();
    expect(await screen.findByText('1 retrying · 1 gave up')).toBeInTheDocument();
    expect(screen.getByText('1 of 2 allowed')).toBeInTheDocument();

    await user.click(screen.getByRole('tab', { name: /Dead list/ }));
    expect(screen.getAllByRole('row')).toHaveLength(2); // the header and the dead job
    await user.click(screen.getByRole('tab', { name: /^All/ }));

    await user.click(screen.getByRole('button', { name: `Cancel job ${waiting.id}` }));
    expect(await screen.findByText(`Job #${waiting.id} was cancelled.`)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: `Cancel job ${running.id}` }));
    expect(await screen.findByText(`Job #${running.id} stops at its next step.`)).toBeInTheDocument();
    await waitFor(() => expect(within(rowOf(running.id)).getByText('Stopping')).toBeInTheDocument());

    await user.click(screen.getByRole('button', { name: `Retry job ${dead.id}` }));
    expect(await screen.findByText(`Job #${dead.id} will be tried again.`)).toBeInTheDocument();
    expect(bg.requests.map((q) => `${q.method} ${q.path}`)).toEqual([
      `POST /api/v2/jobs/${waiting.id}/cancel`,
      `POST /api/v2/jobs/${running.id}/cancel`,
      `POST /api/v2/jobs/${dead.id}/retry`,
    ]);
  });

  it('a job opens with every try and the missed-work rule; "Pause new jobs" holds back every kind', async () => {
    const { dead } = seedQueue();
    const { user } = renderApp('/jobs');
    await user.click(await screen.findByRole('button', { name: 'Apply the retention rules' }));
    const dialog = await screen.findByRole('dialog', { name: `Job #${dead.id}` });
    expect(await within(dialog).findByText(/Try 5: .* · error · 1 s/)).toBeInTheDocument();
    expect(within(dialog).getByText(/If it is missed while the computer is off: drop/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole('button', { name: 'Close' }));

    await user.click(screen.getByRole('button', { name: 'Pause new jobs' }));
    expect(await screen.findByRole('button', { name: 'Let new jobs start' })).toBeInTheDocument();
    expect(bg.kinds.every((k) => k.paused)).toBe(true);
  });
});

describe('Reminders, briefing and uploads', () => {
  it('lists reminders with their missed-work rule; create and edit (only what changed is sent)', async () => {
    seedKind({ kind: 'reminder.fire', missed_once: 'run_late', missed_repeating: 'merge' });
    seedReminder({ title: 'Water the plants', rule: 'FREQ=WEEKLY' });
    const { user } = renderApp('/jobs/schedule');
    expect(await screen.findByText('Water the plants')).toBeInTheDocument();
    expect(await screen.findByText('Merge if several missed')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'New reminder' }));
    const dialog = await screen.findByRole('dialog', { name: 'New reminder' });
    await user.type(within(dialog).getByLabelText(/^Title/), 'Call the bank');
    await user.selectOptions(within(dialog).getByLabelText('Repeat'), 'weekdays');
    await user.click(within(dialog).getByRole('button', { name: 'Set reminder' }));
    expect(await screen.findByText('Call the bank')).toBeInTheDocument();
    expect(bg.requests.at(-1)?.body).toMatchObject({
      title: 'Call the bank',
      repeat: 'FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR',
    });
    expect(screen.getAllByText('Merge if several missed')).toHaveLength(2); // both repeat

    await user.click(screen.getByRole('button', { name: 'Edit Water the plants' }));
    const edit = await screen.findByRole('dialog', { name: 'Edit reminder' });
    await user.type(within(edit).getByLabelText('Note'), 'the balcony ones');
    await user.click(within(edit).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(bg.requests.at(-1)?.method).toBe('PATCH'));
    expect(bg.requests.at(-1)?.body).toEqual({ note: 'the balcony ones' });
    expect(await screen.findByText('the balcony ones')).toBeInTheDocument();
  });

  it('the laptop was closed: shows what was missed and what happened to it; the briefing turns on', async () => {
    seedKind({
      kind: 'briefing.daily',
      missed_once: 'merge',
      why: 'one briefing covering the whole time away is useful',
    });
    bg.notifications.push(
      {
        id: 1,
        kind: 'reminder',
        title: 'Pay rent',
        body: '',
        data: {},
        due_at: '2026-12-26T03:30:00Z',
        late_seconds: 6120,
        schedule_id: 'r1',
        job_id: null,
        created_at: '2026-12-26T05:12:00Z',
        read_at: null,
      },
      {
        id: 2,
        kind: 'reminder',
        title: 'Stand-up',
        body: '',
        data: { merged: { count: 3, first: '2026-12-23 09:00', last: '2026-12-25 09:00' } },
        due_at: null,
        late_seconds: null,
        schedule_id: 'r2',
        job_id: null,
        created_at: '2026-12-26T05:13:00Z',
        read_at: null,
      },
    );
    seedJob({
      kind: 'maintenance.daily',
      status: 'dropped',
      note: 'missed while off; only the newest clean-up matters',
    });
    const { user } = renderApp('/jobs/schedule');
    expect(await screen.findByText(/"Pay rent" was due .* It ran 1 h 42 min late/)).toBeInTheDocument();
    expect(screen.getByText(/"Stand-up" was missed 3 times while off/)).toBeInTheDocument();
    expect(screen.getByText(/maintenance\.daily .* was dropped: missed while off/)).toBeInTheDocument();

    expect(await screen.findByText(/No daily briefing/)).toBeInTheDocument();
    expect(screen.getByText(/If the computer was off: merge if several missed/)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Turn on' }));
    expect(await screen.findByText(/Every day at 07:30/)).toBeInTheDocument();
    expect(bg.requests.at(-1)).toMatchObject({ method: 'PUT', body: { time: '07:30' } });
  });

  it('an upload can be paused and resumed (nothing sent twice), and is checked before it is kept', async () => {
    cal.workspaces.set('Docs', 'C:\\Users\\me\\Docs');
    bg.slowPieces = true; // the first piece hangs, as on a slow network
    const { user } = renderApp('/jobs/schedule');
    await screen.findByRole('button', { name: 'Add files' });
    await waitFor(() => expect(screen.getByRole('button', { name: 'Add files' })).toBeEnabled());
    const file = new File(['0123456789'], 'notes.txt', { type: 'text/plain' }); // 10 bytes, pieces of 4
    await user.upload(screen.getByTestId('upload-input'), file);
    const row = await screen.findByRole('listitem', { name: 'Upload notes.txt' });
    await user.click(await within(row).findByRole('button', { name: 'Pause' }));
    expect(await within(row).findByText('Paused at 0%')).toBeInTheDocument();

    bg.slowPieces = false;
    await user.click(within(row).getByRole('button', { name: 'Resume' }));
    expect(await within(row).findByText('Saved', {}, { timeout: 4000 })).toBeInTheDocument();
    expect(bg.pieces.map((p) => p.range)).toEqual(['bytes 0-3/10', 'bytes 4-7/10', 'bytes 8-9/10']);
    expect(new TextDecoder().decode([...bg.uploads.values()][0]!.data)).toBe('0123456789');
  });

  it('a blocked file says why; a file refused by the safety check says why; cancel deletes it', async () => {
    cal.workspaces.set('Docs', 'C:\\Users\\me\\Docs');
    bg.rejectOnCheck = 'it looks like a program, not a document';
    const { user } = renderApp('/jobs/schedule');
    await waitFor(() => expect(screen.getByRole('button', { name: 'Add files' })).toBeEnabled());
    await user.upload(screen.getByTestId('upload-input'), new File(['MZ'], 'setup.exe'));
    const exe = await screen.findByRole('listitem', { name: 'Upload setup.exe' });
    expect(await within(exe).findByText('Blocked: blocked: not a document type (.exe)')).toBeInTheDocument();

    await user.upload(screen.getByTestId('upload-input'), new File(['abc'], 'report.pdf'));
    const pdf = await screen.findByRole('listitem', { name: 'Upload report.pdf' });
    expect(
      await within(pdf).findByText('Blocked: it looks like a program, not a document', {}, { timeout: 4000 }),
    ).toBeInTheDocument();

    bg.slowPieces = true;
    await user.upload(screen.getByTestId('upload-input'), new File(['0123456789'], 'big.txt'));
    const big = await screen.findByRole('listitem', { name: 'Upload big.txt' });
    await user.click(await within(big).findByRole('button', { name: 'Cancel upload big.txt' }));
    expect(await within(big).findByText('Cancelled')).toBeInTheDocument();
    await waitFor(() => expect(bg.requests.at(-1)?.method).toBe('DELETE'));
  });
});
