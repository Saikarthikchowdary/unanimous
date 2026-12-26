/** Documents: three pages under one header. The live feed keeps indexing progress up to date. */
import { NavLink, Outlet } from 'react-router';
import { useFeed } from '../jobs/useFeed';
import styles from './Knowledge.module.scss';

export function DocumentsLayout() {
  useFeed();
  return (
    <div className={styles.page}>
      <nav className={styles.tabs} aria-label="Documents pages">
        <NavLink to="/documents" end>
          Folders
        </NavLink>
        <NavLink to="/documents/ask">Ask</NavLink>
        <NavLink to="/documents/quality">Contradictions &amp; quality</NavLink>
      </nav>
      <Outlet />
    </div>
  );
}
