import type { ReactNode } from 'react';
import { Navigate, useLocation } from 'react-router';
import { useAppSelector } from '../../app/hooks';

/** Screens need an address and a token; without them, go to Connect (and come back afterwards). */
export function RequireConnection({ children }: { children: ReactNode }) {
  const { origin, token } = useAppSelector((state) => state.connection);
  const location = useLocation();
  if (!origin || !token) return <Navigate to="/connect" replace state={{ from: location.pathname }} />;
  return <>{children}</>;
}
