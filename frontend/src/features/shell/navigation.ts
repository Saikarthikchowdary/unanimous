import type { IconName } from '../../components/Icon';

export interface NavItem {
  path: string;
  label: string;
  icon: IconName;
  /** The UI milestone that builds this screen. Screens not built yet say so honestly. */
  milestone: number;
}

export interface NavGroup {
  label: string;
  items: NavItem[];
}

/** The rail, as in the Lumi screen map. */
export const NAV: NavGroup[] = [
  { label: 'Talk', items: [{ path: '/chat', label: 'Chat', icon: 'message-square', milestone: 4 }] },
  {
    label: 'Workspace',
    items: [
      { path: '/tasks', label: 'Tasks', icon: 'list-checks', milestone: 2 },
      { path: '/notes', label: 'Notes', icon: 'sticky-note', milestone: 2 },
      { path: '/calendar', label: 'Calendar', icon: 'calendar', milestone: 3 },
      { path: '/files', label: 'Files', icon: 'folder', milestone: 3 },
    ],
  },
  {
    label: 'Knowledge',
    items: [{ path: '/documents', label: 'Documents', icon: 'book-open', milestone: 6 }],
  },
  {
    label: 'Automation',
    items: [
      { path: '/jobs', label: 'Jobs', icon: 'timer', milestone: 4 },
      { path: '/runs', label: 'Runs', icon: 'route', milestone: 7 },
      { path: '/workflows', label: 'Workflows', icon: 'workflow', milestone: 9 },
      { path: '/assistants', label: 'Assistants', icon: 'bot', milestone: 5 },
    ],
  },
  {
    label: 'Trust',
    items: [
      { path: '/approvals', label: 'Approvals', icon: 'shield-check', milestone: 8 },
      { path: '/rules', label: 'Rules', icon: 'sliders-horizontal', milestone: 8 },
      { path: '/audit', label: 'Audit', icon: 'scroll-text', milestone: 8 },
      { path: '/memory', label: 'Memory', icon: 'brain', milestone: 7 },
      { path: '/privacy', label: 'Privacy & data', icon: 'lock', milestone: 8 },
    ],
  },
  {
    label: 'System',
    items: [
      { path: '/usage', label: 'Usage & cost', icon: 'coins', milestone: 5 },
      { path: '/models', label: 'Models', icon: 'cpu', milestone: 5 },
      { path: '/settings', label: 'Settings', icon: 'settings', milestone: 1 },
    ],
  },
];

/** Screens that exist in this build. */
export const BUILT = 8;

export const ALL_ITEMS = NAV.flatMap((group) => group.items);
