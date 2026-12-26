import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { BACKEND, status } from '../../test/fixtures';
import { cal, seedEvent } from '../../test/fakeCalendar';
import { renderApp } from '../../test/render';
import { server } from '../../test/server';

const inZone = (zone: string) =>
  server.use(http.get(`${BACKEND}/api/v2/status`, () => HttpResponse.json({ ...status(), time_zone: zone })));

const helio = () =>
  seedEvent({
    title: 'Helio Foods weekly',
    start_at: '2026-03-04T09:30:00Z', // Wed 15:00 IST
    end_at: '2026-03-04T10:30:00Z',
    timezone: 'Asia/Kolkata',
    recurrence: 'FREQ=WEEKLY;BYDAY=WE',
  });

describe('Calendar', () => {
  it('the late-night flight: lands after midnight in another zone, repeats weekly with one exception', async () => {
    inZone('Europe/Zurich');
    seedEvent({
      title: 'Flight BLR → ZRH',
      start_at: '2026-03-06T18:00:00Z', // Fri 23:30 in Bengaluru = 19:00 in Zurich
      end_at: '2026-03-07T05:10:00Z', // lands Sat 06:10 in Zurich
      timezone: 'Asia/Kolkata',
      recurrence: 'FREQ=WEEKLY;BYDAY=FR',
      exceptions: { '2026-03-13T23:30': { cancelled: true } },
    });
    const { user } = renderApp('/calendar?view=week&date=2026-03-02');
    const pieces = await screen.findAllByRole('button', { name: /^Flight BLR → ZRH, 19:00 → Sat 06:10/ });
    expect(pieces).toHaveLength(2); // Friday until midnight, Saturday from midnight
    expect(pieces[0]).toHaveAccessibleName(/23:30–Sat 10:40 .* in Asia\/Kolkata/); // its own zone too
    expect(screen.getByText(/Shown in Europe\/Zurich/)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Next week' }));
    await waitFor(() => expect(screen.queryAllByRole('button', { name: /^Flight BLR/ })).toHaveLength(0)); // the skipped week
    await user.click(screen.getByRole('button', { name: 'Next week' }));
    expect(await screen.findAllByRole('button', { name: /^Flight BLR/ })).toHaveLength(2);

    await user.click(screen.getAllByRole('button', { name: /^Flight BLR/ })[0] as HTMLElement);
    const when = await screen.findByRole('region', { name: 'When' });
    expect(within(when).getByText('Event time (Asia/Kolkata)')).toBeInTheDocument();
    const exceptions = await screen.findByRole('region', { name: 'Exceptions in this series' });
    expect(within(exceptions).getByText('Skipped')).toBeInTheDocument();
  });

  it('reads "every wednesday 3pm", shows how it understood it, and saves a weekly event', async () => {
    cal.phrases.set('wednesday 3pm', '2026-03-04T09:30:00Z');
    const { user } = renderApp('/calendar?view=week&date=2026-03-02&new=2026-03-02');
    await user.type(await screen.findByLabelText(/Title/), 'Helio Foods weekly');
    fireEvent.change(screen.getByLabelText('When (type it in words)'), {
      target: { value: 'every wednesday 3pm' },
    });
    expect(
      await screen.findByText(/Every week on Wednesday at 15:00 (IST|GMT\+5:30), starting Wed 4 Mar/),
    ).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Looks right/ }));
    expect(screen.getByLabelText('Start')).toHaveValue('2026-03-04T15:00');
    await user.click(screen.getByRole('button', { name: 'Save event' }));
    await waitFor(() => expect(cal.requests.find((r) => r.method === 'POST')).toBeTruthy());
    expect(cal.requests[0]?.body).toMatchObject({
      title: 'Helio Foods weekly',
      start_at: '2026-03-04T09:30:00.000Z',
      recurrence: 'FREQ=WEEKLY;BYDAY=WE',
      timezone: 'Asia/Kolkata',
    });
  });

  it('says when a phrase is not understood, and changes nothing', async () => {
    renderApp('/calendar?new=2026-03-02');
    fireEvent.change(await screen.findByLabelText('When (type it in words)'), {
      target: { value: 'sometime soonish' },
    });
    expect(await screen.findByText(/Not understood/)).toBeInTheDocument();
    expect(screen.getByLabelText('Start')).toHaveValue('2026-03-02T09:00');
  });

  it('asks which events change; "this and following" splits the series from that week', async () => {
    const ev = helio();
    const { user } = renderApp(`/calendar?date=2026-03-09&event=${ev.id}&occ=2026-03-11T15:00`);
    const start = await screen.findByLabelText('Start');
    expect(start).toHaveValue('2026-03-11T15:00');
    fireEvent.change(start, { target: { value: '2026-03-11T16:00' } });
    fireEvent.change(screen.getByLabelText('End'), { target: { value: '2026-03-11T17:00' } });
    await user.click(screen.getByRole('button', { name: 'Save event' }));
    const dialog = await screen.findByRole('dialog', { name: 'Edit repeating event' });
    await user.click(within(dialog).getByLabelText(/This and following events/));
    await user.click(within(dialog).getByRole('button', { name: 'Apply' }));
    await waitFor(() => expect(cal.requests.some((r) => r.path.endsWith('/split'))).toBe(true));
    const split = cal.requests.find((r) => r.path.endsWith('/split'));
    expect(split?.body).toMatchObject({
      occurrence: '2026-03-11T15:00',
      changes: { start_at: '2026-03-11T10:30:00.000Z' },
    });
    expect(split?.headers['if-match']).toBe('"1"');
  });

  it('"only this event" moves one week and lists it as an exception', async () => {
    const ev = helio();
    const { user } = renderApp(`/calendar?date=2026-03-16&event=${ev.id}&occ=2026-03-18T15:00`);
    fireEvent.change(await screen.findByLabelText('Start'), { target: { value: '2026-03-18T16:00' } });
    fireEvent.change(screen.getByLabelText('End'), { target: { value: '2026-03-18T17:00' } });
    await user.click(screen.getByRole('button', { name: 'Save event' }));
    const dialog = await screen.findByRole('dialog', { name: 'Edit repeating event' });
    await user.click(within(dialog).getByLabelText(/Only this event/));
    await user.click(within(dialog).getByRole('button', { name: 'Apply' }));
    await waitFor(() => expect(cal.requests.some((r) => r.method === 'PUT')).toBe(true));
    expect(cal.requests.find((r) => r.method === 'PUT')?.path).toContain('/occurrences/2026-03-18T15%3A00');
    expect(await screen.findByText(/Moved to Wed 18 Mar 16:00/)).toBeInTheDocument();
  });

  it('marks clock changes, explains when a meeting moves for you, and lets weeks start on Sunday', async () => {
    seedEvent({
      title: 'Zurich weekly',
      start_at: '2026-03-04T09:30:00Z', // 10:30 Zurich = 15:00 India
      end_at: '2026-03-04T10:00:00Z',
      timezone: 'Europe/Zurich',
      recurrence: 'FREQ=WEEKLY;BYDAY=WE',
    });
    const { user } = renderApp('/calendar?view=month&date=2026-03-04');
    const day29 = await screen.findByRole('gridcell', { name: 'Sun 29 Mar' });
    expect(within(day29).getByText(/Clocks in Europe\/Zurich go forward 02:00 → 03:00/)).toBeInTheDocument();
    expect(screen.getAllByRole('columnheader')[0]).toHaveTextContent('Mon');

    await user.click(
      within(screen.getByRole('gridcell', { name: 'Wed 4 Mar' })).getByRole('button', {
        name: /^Zurich weekly/,
      }),
    );
    expect(
      await screen.findByText(
        /From Sun 29 Mar this event is at 14:00 .* \(now 15:00\), because Europe\/Zurich changes its clocks and Asia\/Kolkata does not/,
      ),
    ).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText('Week starts'), 'Sunday');
    expect(screen.getAllByRole('columnheader')[0]).toHaveTextContent('Sun');
    expect(localStorage.getItem('lumi.weekStart')).toBe('0');
  });

  it('shows clashes and an empty week honestly', async () => {
    helio();
    seedEvent({ title: 'Beacon review', start_at: '2026-03-04T10:00:00Z', end_at: '2026-03-04T11:00:00Z' });
    const { user } = renderApp('/calendar?view=week&date=2026-03-02');
    expect(await screen.findByText(/1 clash in this week/)).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /^Beacon review.*clashes with another event/ }),
    ).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Previous week' }));
    expect(await screen.findByText('Nothing on the calendar this week.')).toBeInTheDocument();
  });
});
