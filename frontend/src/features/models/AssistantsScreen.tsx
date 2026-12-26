import { Link } from 'react-router';
import { useGetDefaultModelQuery, useListAssistantsQuery, useListModelsQuery } from '../../api/llmApi';
import type { ApiProblem } from '../../api/problems';
import type { AssistantInfo, LlmModel } from '../../api/types';
import { Badge } from '../../components/Badge';
import { SkeletonRows } from '../../components/Panel';
import { ListError } from '../records/ListStates';
import { CHAT_ASSISTANTS } from '../chat/assistants';
import styles from './Models.module.scss';
import { useModelSwitch } from './useModelSwitch';

export function AssistantsScreen() {
  const assistants = useListAssistantsQuery();
  const models = useListModelsQuery();
  const defaults = useGetDefaultModelQuery();
  if (assistants.isLoading) return <SkeletonRows rows={4} label="Loading assistants" />;
  if (assistants.isError || !assistants.data) {
    return (
      <ListError
        problem={assistants.error as ApiProblem}
        what="the assistants"
        onRetry={() => void assistants.refetch()}
      />
    );
  }
  return (
    <div className={styles.page}>
      <header className={styles.head}>
        <div>
          <h1>Assistants</h1>
          <p className={styles.muted}>Who does what, and which model each one uses</p>
        </div>
      </header>
      <div className={styles.assistants}>
        {assistants.data.map((a) => (
          <AssistantCard
            key={a.name}
            assistant={a}
            models={models.data ?? []}
            own={defaults.data?.assistant_models[a.name] ?? null}
          />
        ))}
      </div>
    </div>
  );
}

function AssistantCard({
  assistant,
  models,
  own,
}: {
  assistant: AssistantInfo;
  models: LlmModel[];
  own: string | null;
}) {
  const switcher = useModelSwitch({ kind: 'assistant', name: assistant.name }, assistant.model, models);
  const chat = CHAT_ASSISTANTS.find((c) => c.name === assistant.name);
  return (
    <section className={styles.card} aria-label={`${assistant.name} assistant`}>
      <div className={styles.cardTop}>
        <h2 className={styles.cardH}>{assistant.name[0]!.toUpperCase() + assistant.name.slice(1)}</h2>
        {assistant.changes_data ? (
          <Badge tone="warn">Can change your data</Badge>
        ) : (
          <Badge tone="neutral">Read only</Badge>
        )}
      </div>
      <p>{assistant.description}</p>
      <p className={styles.muted}>
        Model: {assistant.model} ({assistant.model_reason})
      </p>
      <div className={styles.row}>
        <label className={styles.muted}>
          Own model{' '}
          <select
            className={styles.select}
            value={own ?? ''}
            disabled={switcher.busy}
            aria-label={`Model for the ${assistant.name} assistant`}
            onChange={(e) => (e.target.value ? void switcher.start(e.target.value) : void switcher.reset())}
          >
            <option value="">Use the default</option>
            {models.map((m) => (
              <option key={m.id} value={m.id}>
                {m.id}
                {m.available ? '' : ' (not available)'}
              </option>
            ))}
          </select>
        </label>
        {chat ? (
          <Link
            className={styles.chatLink}
            to={chat.name === 'general' ? '/chat' : `/chat?assistant=${chat.name}`}
          >
            Chat with {chat.label.toLowerCase()}
          </Link>
        ) : (
          <span className={styles.muted}>Chat arrives with documents (milestone 6)</span>
        )}
      </div>
      {switcher.dialog}
    </section>
  );
}
