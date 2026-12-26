import { useEffect, useRef, useState } from 'react';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { useLocation, useNavigate } from 'react-router';
import { useAppDispatch, useAppSelector } from '../../app/hooks';
import { displayAddress, normaliseAddress } from '../../api/address';
import type { ApiProblem } from '../../api/problems';
import { lumiApi } from '../../api/lumiApi';
import { Button, IconButton } from '../../components/Button';
import { Field, TextInput } from '../../components/Field';
import { Icon } from '../../components/Icon';
import { LogoMark } from '../../components/Logo';
import { connected, tokenForgotten } from './connectionSlice';
import { connectSchema, type ConnectForm } from './connectSchema';
import { testConnection } from './testConnection';
import styles from './ConnectScreen.module.scss';

/** What went wrong, in the design's two looks: amber for the token, rose for "nothing answered". */
function ProblemCallout({ problem, address }: { problem: ApiProblem; address: string }) {
  if (problem.kind === 'unauthorized') {
    return (
      <div className={`${styles.callout} ${styles.warn}`} role="alert">
        <Icon name="key-round" />
        <div>
          <strong>Token rejected.</strong> The backend answered, but did not accept this token. Check for a
          space at the end, or copy it again from your backend settings.
        </div>
      </div>
    );
  }
  if (problem.kind === 'timeout') {
    return (
      <div className={`${styles.callout} ${styles.warn}`} role="alert">
        <Icon name="clock" />
        <div>
          <strong>The backend is slow to answer.</strong> Something is listening at {address}, but it did not
          reply within 8 seconds. It may still be starting. Wait a moment and connect again.
        </div>
      </div>
    );
  }
  if (problem.kind === 'unreachable') {
    return (
      <div className={`${styles.callout} ${styles.error}`} role="alert">
        <Icon name="wifi-off" />
        <div>
          <strong>Nothing answered at {address}.</strong>
          <p className={styles.tryTitle}>Try this:</p>
          <ol className={styles.steps}>
            <li>
              Start the backend: <code>assistant serve</code>
            </li>
            <li>Check the port. The backend prints it when it starts (8765 unless you changed it).</li>
            <li>
              If it is running, allow this page in its CORS list: add <code>{window.location.origin}</code> to{' '}
              <code>cors_origins</code> in config.toml.
            </li>
          </ol>
        </div>
      </div>
    );
  }
  return (
    <div className={`${styles.callout} ${styles.error}`} role="alert">
      <Icon name="circle-alert" />
      <div>{problem.message}</div>
    </div>
  );
}

export function ConnectScreen() {
  const dispatch = useAppDispatch();
  const navigate = useNavigate();
  const location = useLocation();
  const saved = useAppSelector((state) => state.connection);
  const [problem, setProblem] = useState<{ problem: ApiProblem; address: string } | null>(null);
  const [showToken, setShowToken] = useState(false);
  // The check in flight, so Cancel and leaving the screen can stop it.
  const abortRef = useRef<AbortController | null>(null);

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
    setValue,
  } = useForm<ConnectForm>({
    resolver: zodResolver(connectSchema),
    defaultValues: { address: saved.origin ? displayAddress(saved.origin) : '127.0.0.1:8765', token: '' },
  });

  useEffect(() => () => abortRef.current?.abort(), []);

  const onSubmit = async (form: ConnectForm) => {
    const check = normaliseAddress(form.address);
    if (!check.ok) return;
    setProblem(null);
    abortRef.current?.abort();
    abortRef.current = new AbortController();
    const result = await testConnection(check.origin, form.token, abortRef.current.signal);
    if (!result.ok) {
      if (result.problem.kind !== 'cancelled')
        setProblem({ problem: result.problem, address: displayAddress(check.origin) });
      return;
    }
    dispatch(lumiApi.util.resetApiState());
    dispatch(connected({ origin: check.origin, token: form.token }));
    const from = (location.state as { from?: string } | null)?.from;
    void navigate(from && from !== '/connect' ? from : '/', { replace: true });
  };

  const forget = () => {
    dispatch(tokenForgotten());
    setValue('token', '');
    setProblem(null);
  };

  return (
    <main className={styles.page} id="main">
      <div className={styles.card}>
        <div className={styles.head}>
          <LogoMark size={40} />
          <h1 className={styles.title}>Connect to Lumi</h1>
          <p className={styles.lead}>
            Lumi runs on your own computer. Enter the address of your backend and the API token it gave you.
          </p>
        </div>

        {problem ? <ProblemCallout problem={problem.problem} address={problem.address} /> : null}

        <form className={styles.form} onSubmit={(event) => void handleSubmit(onSubmit)(event)} noValidate>
          <fieldset className={styles.fieldset} disabled={isSubmitting}>
            <Field
              label="Backend address"
              required
              error={errors.address?.message}
              help="On this computer only, for example 127.0.0.1:8765."
            >
              {({ inputId, describedBy, invalid }) => (
                <TextInput
                  id={inputId}
                  icon="server"
                  placeholder="127.0.0.1:8765"
                  autoComplete="off"
                  spellCheck={false}
                  aria-describedby={describedBy}
                  invalid={invalid || problem?.problem.kind === 'unreachable'}
                  {...register('address')}
                />
              )}
            </Field>
            <Field
              label="API token"
              required
              error={errors.token?.message}
              help="Kept for this browser session only. It is never put in the address bar or in logs."
            >
              {({ inputId, describedBy, invalid }) => (
                <TextInput
                  id={inputId}
                  icon="key-round"
                  type={showToken ? 'text' : 'password'}
                  autoComplete="off"
                  spellCheck={false}
                  aria-describedby={describedBy}
                  invalid={invalid || problem?.problem.kind === 'unauthorized'}
                  trailing={
                    <IconButton
                      icon={showToken ? 'eye-off' : 'eye'}
                      label={showToken ? 'Hide token' : 'Show token'}
                      onClick={() => setShowToken((v) => !v)}
                    />
                  }
                  {...register('token')}
                />
              )}
            </Field>
          </fieldset>
          <Button
            type="submit"
            variant="primary"
            size="large"
            loading={isSubmitting}
            loadingText="Connecting…"
            className={styles.submit}
          >
            Connect
          </Button>
          {isSubmitting ? (
            <Button variant="ghost" onClick={() => abortRef.current?.abort()}>
              Cancel
            </Button>
          ) : null}
        </form>

        {saved.token ? (
          <button type="button" className={styles.forget} onClick={forget}>
            Forget this token
          </button>
        ) : null}
      </div>
      <p className={styles.foot}>
        <Icon name="lock" size={14} /> Nothing leaves this computer except calls to your LLM provider, made by
        the backend.
      </p>
    </main>
  );
}
