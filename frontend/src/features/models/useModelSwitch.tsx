/**
 * Changing a model (the default, or one assistant's) is checked first and never half-done:
 *
 *   check ──errors──▶ "Cannot make X the default" + what was checked; nothing changes
 *         ──warnings─▶ "Make X the default?" (stronger / dearer) → yes sends confirm=true
 *         ──ok───────▶ change it
 *
 * The backend decides (GET /llm/check, then PUT). If the change is refused anyway (something changed
 * in between), the check is run again and shown.
 */
import { useState } from 'react';
import {
  useLazyCheckModelQuery,
  useSetAssistantModelMutation,
  useSetDefaultModelMutation,
} from '../../api/llmApi';
import type { ApiProblem } from '../../api/problems';
import type { LlmModel, SwitchCheck } from '../../api/types';
import { useToast } from '../../components/toast';
import { SwitchDialog } from './SwitchDialog';
import { targetWords, type Pending, type SwitchTarget } from './switchTypes';

export function useModelSwitch(target: SwitchTarget, current: string, models: LlmModel[]) {
  const toast = useToast();
  const [check, checking] = useLazyCheckModelQuery();
  const [setDefault, savingDefault] = useSetDefaultModelMutation();
  const [setAssistant, savingAssistant] = useSetAssistantModelMutation();
  const [pending, setPending] = useState<Pending | null>(null);
  const [problem, setProblem] = useState<string | null>(null);

  const save = async (model: string | null, confirm: boolean) => {
    if (target.kind === 'default') return setDefault({ model: model!, confirm }).unwrap();
    return setAssistant({ name: target.name, model, confirm }).unwrap();
  };

  const start = async (model: string) => {
    setProblem(null);
    let result: SwitchCheck;
    try {
      result = await check({
        model,
        assistant: target.kind === 'assistant' ? target.name : undefined,
      }).unwrap();
    } catch (caught) {
      toast({ tone: 'error', text: (caught as ApiProblem).message });
      return;
    }
    if (!result.ok || result.warnings.length) {
      setPending({ model, check: result });
      return;
    }
    await go(model, false);
  };

  const go = async (model: string, confirm: boolean) => {
    try {
      await save(model, confirm);
      setPending(null);
      toast({ tone: 'success', text: `${model} is now ${targetWords(target)}.` });
    } catch (caught) {
      const p = caught as ApiProblem;
      if (p.code === 'model_unavailable' || p.code === 'confirmation_required') {
        await start(model); // show what the backend found now
      } else {
        setProblem(p.detail ?? p.message);
      }
    }
  };

  /** An assistant back to the default model. */
  const reset = async () => {
    try {
      await save(null, true);
      toast({ tone: 'success', text: 'It uses the default model again.' });
    } catch (caught) {
      toast({ tone: 'error', text: (caught as ApiProblem).message });
    }
  };

  const dialog = pending ? (
    <SwitchDialog
      pending={pending}
      target={target}
      current={current}
      model={models.find((m) => m.id === pending.model)}
      busy={checking.isFetching || savingDefault.isLoading || savingAssistant.isLoading}
      problem={problem}
      onClose={() => setPending(null)}
      onRetry={() => void start(pending.model)}
      onConfirm={() => void go(pending.model, true)}
    />
  ) : null;

  return {
    start,
    reset,
    dialog,
    busy: checking.isFetching || savingDefault.isLoading || savingAssistant.isLoading,
  };
}
