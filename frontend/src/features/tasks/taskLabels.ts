import type { Priority, TaskSort, TaskStatus } from '../../api/types';

export const PRIORITY_LABEL: Record<Priority, string> = {
  urgent: 'Urgent',
  high: 'High',
  normal: 'Medium',
  low: 'Low',
};
export const PRIORITY_TONE: Record<Priority, 'error' | 'warn' | 'info' | 'neutral'> = {
  urgent: 'error',
  high: 'error',
  normal: 'warn',
  low: 'info',
};
export const STATUS_LABEL: Record<TaskStatus, string> = {
  todo: 'To do',
  in_progress: 'In progress',
  done: 'Done',
  cancelled: 'Cancelled',
};
export const SORT_LABEL: Record<TaskSort, string> = {
  due: 'Due date',
  priority: 'Priority',
  updated: 'Recently changed',
  created: 'Newest',
  title: 'Title A–Z',
  status: 'Status',
};
export const OPEN = 'todo,in_progress';
