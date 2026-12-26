import { useGetStatusQuery } from '../api/lumiApi';

/** The user's time zone, from the backend's setting (the browser's zone until it has answered). */
export function useTimeZone(): string {
  const { data } = useGetStatusQuery();
  return data?.time_zone ?? Intl.DateTimeFormat().resolvedOptions().timeZone;
}
