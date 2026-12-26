import { useState } from 'react';
import { useParseTimeQuery } from '../../api/calendarApi';
import { Button } from '../../components/Button';
import { TextInput } from '../../components/Field';
import { dayLabel, dayOf, clock, zoneName } from '../../lib/calendar';
import { describeRule, splitRepeatPhrase, type RepeatChoice } from '../../lib/rrule';
import { useDebounced } from '../../lib/useDebounced';
import styles from './Calendar.module.scss';

export interface Understood {
  at: string;
  allDay: boolean;
  repeat: RepeatChoice | null;
}

/**
 * "When (type it in words)": the backend reads the moment ("next Friday 5pm"), this box reads "every ...",
 * and shows how both were understood BEFORE anything is put in the form. Nothing is guessed.
 */
export function PhraseBox({ zone, onUse }: { zone: string; onUse: (u: Understood) => void }) {
  const [text, setText] = useState('');
  const settled = useDebounced(text.trim(), 350);
  const { repeat, rest } = splitRepeatPhrase(settled);
  const parsed = useParseTimeQuery({ text: rest, timezone: zone }, { skip: rest.length === 0 });
  const waiting = text.trim() !== settled || parsed.isFetching;
  const result = parsed.currentData;
  let body = null;
  if (!settled) body = null;
  else if (waiting) body = <span className={styles.muted}>Reading…</span>;
  else if (parsed.isError) {
    body = (
      <span className={styles.muted}>
        Could not reach the backend to read this. Pick the time below instead.
      </span>
    );
  } else if (result && !result.understood) {
    body = (
      <span>
        <strong>Not understood.</strong> Try “next Friday 5pm”, “tomorrow 9am”, “12 March 15:00” or “every
        Monday 9am”. Nothing was changed.
      </span>
    );
  } else if (result?.at) {
    const at = Date.parse(result.at);
    const day = dayLabel(dayOf(at, zone), dayOf(Date.parse(result.at), zone).year);
    const when = result.all_day
      ? `${day} (no time given: starts at 00:00)`
      : `${clock(at, zone)} ${zoneName(at, zone)}`;
    const summary = repeat
      ? `${describeRule(repeat)} at ${result.all_day ? '00:00' : when}, starting ${day}`
      : result.all_day
        ? when
        : `${day}, ${when}`;
    body = (
      <>
        <span>
          <strong>Understood as:</strong> {summary}
        </span>
        <Button
          size="small"
          variant="ghost"
          icon="check"
          onClick={() => onUse({ at: result.at as string, allDay: Boolean(result.all_day), repeat })}
        >
          Looks right, use it
        </Button>
      </>
    );
  }
  return (
    <div className={styles.phrase}>
      <label className={styles.small} htmlFor="when-words">
        When (type it in words)
      </label>
      <TextInput
        id="when-words"
        icon="sparkles"
        placeholder="e.g. next Friday 5pm, every Wednesday 3pm"
        value={text}
        onChange={(e) => setText(e.target.value)}
        aria-describedby="when-understood"
      />
      <div id="when-understood" className={styles.understood} aria-live="polite">
        {body}
      </div>
    </div>
  );
}
