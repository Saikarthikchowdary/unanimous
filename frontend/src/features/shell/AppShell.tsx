import { Suspense, useEffect } from 'react';
import { NavLink, Outlet, useLocation } from 'react-router';
import { useAppSelector } from '../../app/hooks';
import { Icon } from '../../components/Icon';
import { Logo, LogoMark } from '../../components/Logo';
import { SkeletonRows } from '../../components/Panel';
import { formatUsd } from '../../lib/money';
import { ALL_ITEMS, BUILT, NAV } from './navigation';
import { ApprovalPopup } from '../trust/ApprovalPopup';
import { DryRunBanner } from '../trust/DryRunBanner';
import { BannerSlot } from './BannerSlot';
import { StatusPill } from './StatusPill';
import { useConnectionMonitor } from './useConnectionMonitor';
import styles from './AppShell.module.scss';

function titleFor(pathname: string): string {
  return ALL_ITEMS.find((item) => pathname.startsWith(item.path))?.label ?? 'Lumi';
}

export function AppShell() {
  const location = useLocation();
  const status = useConnectionMonitor();
  const health = useAppSelector((state) => state.connection.health);
  const title = titleFor(location.pathname);
  const name = status.data?.user_name ?? '';

  useEffect(() => {
    document.title = `${title} · Lumi`;
  }, [title]);

  const retry = () => void status.refetch();

  return (
    <div className={styles.shell}>
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <nav className={styles.rail} aria-label="Main">
        <div className={styles.brand}>
          <span className={styles.brandFull}>
            <Logo />
          </span>
          <span className={styles.brandMark}>
            <LogoMark />
          </span>
        </div>
        <div className={styles.groups}>
          {NAV.map((group) => (
            <div key={group.label} className={styles.group}>
              <p className={styles.groupLabel}>{group.label}</p>
              <ul>
                {group.items.map((item) => (
                  <li key={item.path}>
                    <NavLink
                      to={item.path}
                      title={item.label}
                      className={({ isActive }) => [styles.link, isActive ? styles.active : ''].join(' ')}
                    >
                      <Icon name={item.icon} size={18} />
                      <span className={styles.linkText}>{item.label}</span>
                      {item.milestone > BUILT ? (
                        <span className={styles.soon} aria-label="not built yet">
                          M{item.milestone}
                        </span>
                      ) : null}
                    </NavLink>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
        <div className={styles.profile}>
          <span className={styles.avatar} aria-hidden="true">
            {name ? name.charAt(0).toUpperCase() : '?'}
          </span>
          <span className={styles.profileText}>
            <span className={styles.profileName}>{name || 'You'}</span>
            <span className={styles.profileSub}>{status.data?.time_zone ?? ''}</span>
          </span>
        </div>
      </nav>
      <div className={styles.main}>
        <header className={styles.topbar}>
          <h1 className={styles.title}>{title}</h1>
          <div className={styles.topRight}>
            {status.data && health !== 'unauthorized' ? (
              <span className={styles.cost} title="LLM spending today, as counted by the backend">
                <Icon name="coins" size={14} /> Today {formatUsd(status.data.cost_today_usd)}
              </span>
            ) : null}
            <StatusPill onRetry={retry} version={status.data?.version} />
          </div>
        </header>
        <BannerSlot status={status.data} onRetry={retry} />
        <DryRunBanner status={status.data} />
        {status.data && (health === 'connected' || health === 'slow') ? <ApprovalPopup /> : null}
        <main id="main" className={styles.content} tabIndex={-1}>
          <Suspense fallback={<SkeletonRows rows={4} label="Loading" />}>
            <Outlet />
          </Suspense>
        </main>
      </div>
    </div>
  );
}
