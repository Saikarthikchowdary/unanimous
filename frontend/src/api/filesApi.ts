/**
 * Allowed folders and the file browser. The backend decides what is inside an allowed folder; the
 * screen never builds a path outside one itself. Adding or removing one folder changes only that entry in
 * config.toml (the backend reads the file fresh), so two open screens cannot undo each other's folders.
 */
import { lumiApi } from './lumiApi';
import type { FileEntry, PathLocation, Workspace } from './types';

export const filesApi = lumiApi.injectEndpoints({
  endpoints: (build) => ({
    listWorkspaces: build.query<Workspace[], void>({
      query: () => ({ path: '/api/v2/files' }),
      providesTags: ['Workspace'],
    }),
    addWorkspace: build.mutation<Workspace[], { path: string; name?: string }>({
      query: ({ path, name }) => ({
        path: '/api/v2/files/workspaces',
        method: 'POST',
        body: name ? { path, name } : { path },
      }),
      invalidatesTags: ['Workspace', 'Folder', 'Settings'],
    }),
    removeWorkspace: build.mutation<Workspace[], string>({
      query: (name) => ({ path: `/api/v2/files/workspaces/${encodeURIComponent(name)}`, method: 'DELETE' }),
      invalidatesTags: ['Workspace', 'Folder', 'Settings'],
    }),
    listFolder: build.query<FileEntry[], { workspace: string; path: string }>({
      query: ({ workspace, path }) => ({
        path: `/api/v2/files/${encodeURIComponent(workspace)}`,
        query: path ? { path } : {},
      }),
      providesTags: ['Folder'],
    }),
    locatePath: build.mutation<PathLocation, string>({
      query: (path) => ({ path: '/api/v2/files/locate', method: 'POST', body: { path } }),
    }),
  }),
});

export const {
  useListWorkspacesQuery,
  useAddWorkspaceMutation,
  useRemoveWorkspaceMutation,
  useListFolderQuery,
  useLocatePathMutation,
} = filesApi;
