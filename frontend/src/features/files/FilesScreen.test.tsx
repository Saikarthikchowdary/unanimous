import { screen, waitFor, within } from '@testing-library/react';
import { cal } from '../../test/fakeCalendar';
import { renderApp } from '../../test/render';

const alpha = () => {
  cal.workspaces.set('Alpha', 'D:\\Work\\Alpha');
  cal.folders.set('Alpha:', [
    { name: 'Reports', path: 'Reports', type: 'folder', size: null },
    { name: 'Risks.md', path: 'Risks.md', type: 'file', size: 6144 },
  ]);
  cal.folders.set('Alpha:Reports', [
    { name: 'Alpha budget v3.xlsx', path: 'Reports/Alpha budget v3.xlsx', type: 'file', size: 86016 },
  ]);
};

describe('Files', () => {
  it('browses only allowed folders', async () => {
    alpha();
    const { user } = renderApp('/files');
    const folders = await screen.findByRole('region', { name: 'Folders Lumi may use' });
    expect(within(folders).getByText('D:\\Work\\Alpha')).toBeInTheDocument();
    await user.click(await screen.findByRole('button', { name: /Reports/ }));
    expect(await screen.findByText('Alpha budget v3.xlsx')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Reports' })).toHaveAttribute('aria-current', 'page');
  });

  it('blocks a path outside with a clear message, and can allow it', async () => {
    alpha();
    const { user } = renderApp('/files');
    await user.type(
      await screen.findByLabelText('Open a folder by its full path'),
      'C:\\Users\\Meera\\Pictures',
    );
    await user.click(screen.getByRole('button', { name: 'Open' }));
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('That folder is outside the folders you allowed.');
    expect(alert).toHaveTextContent('Opening C:\\Users\\Meera\\Pictures was blocked.');
    await user.click(within(alert).getByRole('button', { name: 'Add this folder' }));
    cal.folders.set('Pictures:', []);
    await user.click(screen.getByRole('button', { name: 'Allow this folder' }));
    await waitFor(() => expect(cal.workspaces.get('Pictures')).toBe('C:\\Users\\Meera\\Pictures'));
    expect(await screen.findByText('This folder is empty')).toBeInTheDocument();
  });

  it("opens a typed path that is inside, and shows the backend's refusal for a bad folder", async () => {
    alpha();
    const { user } = renderApp('/files');
    await user.type(
      await screen.findByLabelText('Open a folder by its full path'),
      'D:\\Work\\Alpha\\Reports',
    );
    await user.click(screen.getByRole('button', { name: 'Open' }));
    expect(await screen.findByText('Alpha budget v3.xlsx')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Add folder' }));
    await user.type(screen.getByLabelText(/Folder \(full path\)/), 'relative\\folder');
    await user.click(screen.getByRole('button', { name: 'Allow this folder' }));
    expect(await screen.findByText('give the full path of the folder')).toBeInTheDocument();
  });

  it('removes a folder after asking, and says nothing on disk is deleted', async () => {
    alpha();
    const { user } = renderApp('/files');
    await user.click(await screen.findByRole('button', { name: 'Stop allowing D:\\Work\\Alpha' }));
    const dialog = await screen.findByRole('dialog', { name: 'Stop allowing this folder?' });
    expect(dialog).toHaveTextContent('Nothing on disk is deleted');
    await user.click(within(dialog).getByRole('button', { name: 'Stop allowing' }));
    await waitFor(() => expect(cal.workspaces.size).toBe(0));
    expect(await screen.findByText('Nothing to browse yet')).toBeInTheDocument();
  });
});
