/** Assistants: the overview from M5, plus the meeting, presentation and email assistants (M7). */
import { NavLink, Outlet } from 'react-router';
import { useFeed } from '../jobs/useFeed';
import styles from '../runs/Runs.module.scss';

export function AssistantsLayout() {
  useFeed();
  return (
    <div className={styles.page}>
      <nav className={styles.tabs} aria-label="Assistants pages">
        <NavLink to="/assistants" end>
          Overview
        </NavLink>
        <NavLink to="/assistants/meetings">Meeting notes</NavLink>
        <NavLink to="/assistants/present">Presentation &amp; email</NavLink>
      </nav>
      <Outlet />
    </div>
  );
}
