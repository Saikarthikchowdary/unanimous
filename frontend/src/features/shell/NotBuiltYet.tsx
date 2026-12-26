import { StatePanel } from '../../components/Panel';
import type { NavItem } from './navigation';

/** An honest placeholder: the screen exists in the plan but not yet in the app. No fake data. */
export function NotBuiltYet({ item }: { item: NavItem }) {
  return (
    <StatePanel illustration="empty-list" title={`${item.label} arrives in milestone ${item.milestone}`}>
      This screen is not built yet. The backend already has it; the screen comes in UI milestone{' '}
      {item.milestone}.
    </StatePanel>
  );
}
