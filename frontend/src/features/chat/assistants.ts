import type { IconName } from '../../components/Icon';

/** The assistants with a chat of their own (brief: general, personal, calendar and task). */
export const CHAT_ASSISTANTS: { name: string; label: string; icon: IconName }[] = [
  { name: 'general', label: 'General', icon: 'message-square' },
  { name: 'personal', label: 'Personal', icon: 'bot' },
  { name: 'calendar', label: 'Calendar', icon: 'calendar' },
  { name: 'tasks', label: 'Tasks', icon: 'list-checks' },
];

export const assistantLabel = (name: string | undefined) =>
  CHAT_ASSISTANTS.find((a) => a.name === name)?.label ??
  (name ? name[0]!.toUpperCase() + name.slice(1) : 'Lumi');
