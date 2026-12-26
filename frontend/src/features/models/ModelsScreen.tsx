import { useGetDefaultModelQuery, useGetLlmSettingsQuery, useListProvidersQuery } from '../../api/llmApi';
import type { ApiProblem } from '../../api/problems';
import type { LlmModel } from '../../api/types';
import { Badge } from '../../components/Badge';
import { Button } from '../../components/Button';
import { SkeletonRows } from '../../components/Panel';
import { formatUsdExact } from '../../lib/money';
import { ListError } from '../records/ListStates';
import styles from './Models.module.scss';
import { useModelSwitch } from './useModelSwitch';

const contextText = (n: number | null) =>
  n === null ? '—' : n >= 1_000_000 ? `${n / 1_000_000}M` : `${Math.round(n / 1000)}k`;

export function ModelsScreen() {
  const providers = useListProvidersQuery();
  const defaults = useGetDefaultModelQuery();
  const settings = useGetLlmSettingsQuery();
  const models: LlmModel[] = (providers.data ?? []).flatMap((p) => p.models);
  const current = defaults.data?.model ?? '';
  const fallback = defaults.data?.fallback_order ?? [];
  const switcher = useModelSwitch({ kind: 'default' }, current, models);

  if (providers.isLoading || defaults.isLoading) return <SkeletonRows rows={6} label="Loading models" />;
  if (providers.isError || defaults.isError) {
    return (
      <ListError
        problem={(providers.error ?? defaults.error) as ApiProblem}
        what="the models"
        onRetry={() => {
          void providers.refetch();
          void defaults.refetch();
        }}
      />
    );
  }

  const usedBy = (id: string) =>
    Object.entries(defaults.data?.assistant_models ?? {})
      .filter(([, m]) => m === id)
      .map(([a]) => a);

  return (
    <div className={styles.page}>
      <header className={styles.head}>
        <div>
          <h1>Models</h1>
          <p className={styles.muted}>Providers, prices (US$ per million tokens) and the default model</p>
        </div>
        <Button
          icon="refresh-cw"
          onClick={() => {
            void providers.refetch();
            void defaults.refetch();
          }}
        >
          Refresh list
        </Button>
      </header>

      <div className={styles.card}>
        <table className={styles.table} aria-label="Models">
          <thead>
            <tr>
              <th scope="col">Provider</th>
              <th scope="col">Model</th>
              <th scope="col">Input / 1M</th>
              <th scope="col">Output / 1M</th>
              <th scope="col">Context</th>
              <th scope="col">Role</th>
              <th scope="col">Status</th>
              <th scope="col">
                <span className={styles.srOnly}>Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {(providers.data ?? []).flatMap((p) =>
              p.models.map((m) => {
                const fb = fallback.indexOf(m.id);
                const by = usedBy(m.id);
                return (
                  <tr key={m.id}>
                    <td>{p.name}</td>
                    <td>
                      <span className={styles.modelName}>{m.display_name}</span>
                      <span className={styles.mono}>{m.id}</span>
                    </td>
                    <td className={styles.num}>{formatUsdExact(m.input_price)}</td>
                    <td className={styles.num}>{formatUsdExact(m.output_price)}</td>
                    <td>{contextText(m.context_window)}</td>
                    <td className={styles.roles}>
                      {m.id === current ? <Badge tone="success">Default</Badge> : null}
                      {fb >= 0 ? <Badge tone="info">{`Fallback ${fb + 1}`}</Badge> : null}
                      {by.length ? <span className={styles.muted}>used by {by.join(', ')}</span> : null}
                    </td>
                    <td>
                      {m.available ? (
                        <Badge tone="success">Available</Badge>
                      ) : (
                        <>
                          <Badge tone="warn">Not available</Badge>
                          <span className={styles.why}>{m.problem}</span>
                        </>
                      )}
                    </td>
                    <td className={styles.actionsCell}>
                      {m.id !== current ? (
                        <Button
                          size="small"
                          variant="ghost"
                          disabled={switcher.busy}
                          onClick={() => void switcher.start(m.id)}
                          aria-label={`Make ${m.id} the default`}
                        >
                          Make default
                        </Button>
                      ) : null}
                    </td>
                  </tr>
                );
              }),
            )}
          </tbody>
        </table>
      </div>

      <section className={styles.card} aria-labelledby="fallback-h">
        <h2 id="fallback-h" className={styles.cardH}>
          Fallback order
        </h2>
        <ol className={styles.order}>
          <li>
            {current} <span className={styles.muted}>(default)</span>
          </li>
          {fallback.map((m) => (
            <li key={m}>
              {m}{' '}
              <span className={styles.muted}>
                if the one before fails
                {settings.data
                  ? ` (after ${settings.data.llm_max_retries} retries, or a time-out of ${settings.data.llm_timeout_seconds} s)`
                  : ''}
              </span>
            </li>
          ))}
        </ol>
        <p className={styles.muted}>
          The order and the retry rules are set in config.toml. Every try, retry and fallback is recorded with
          its reason and cost: see Usage &amp; cost.
        </p>
      </section>
      {switcher.dialog}
    </div>
  );
}
