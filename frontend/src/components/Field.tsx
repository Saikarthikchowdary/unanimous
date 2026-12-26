import { useId, type InputHTMLAttributes, type ReactNode } from 'react';
import { Icon, type IconName } from './Icon';
import styles from './Field.module.scss';

interface FieldProps {
  label: string;
  required?: boolean;
  help?: ReactNode;
  error?: string;
  children: (ids: { inputId: string; describedBy: string | undefined; invalid: boolean }) => ReactNode;
}

/** Label, the control, help text and the error under it, wired for screen readers. */
export function Field({ label, required, help, error, children }: FieldProps) {
  const inputId = useId();
  const helpId = `${inputId}-help`;
  const errorId = `${inputId}-error`;
  const describedBy = [error ? errorId : null, help ? helpId : null].filter(Boolean).join(' ') || undefined;
  return (
    <div className={styles.field}>
      <label htmlFor={inputId} className={styles.label}>
        {label}
        {required ? (
          <span className={styles.required} aria-hidden="true">
            {' '}
            *
          </span>
        ) : null}
      </label>
      {children({ inputId, describedBy, invalid: Boolean(error) })}
      {error ? (
        <p id={errorId} className={styles.error}>
          <Icon name="circle-alert" size={14} />
          {error}
        </p>
      ) : null}
      {help ? (
        <p id={helpId} className={styles.help}>
          {help}
        </p>
      ) : null}
    </div>
  );
}

interface TextInputProps extends InputHTMLAttributes<HTMLInputElement> {
  icon?: IconName;
  invalid?: boolean;
  trailing?: ReactNode;
}

export function TextInput({ icon, invalid, trailing, className, ...rest }: TextInputProps) {
  return (
    <div
      className={[
        styles.inputWrap,
        invalid ? styles.invalid : '',
        rest.disabled ? styles.disabled : '',
        className,
      ]
        .filter(Boolean)
        .join(' ')}
    >
      {icon ? <Icon name={icon} className={styles.leading} /> : null}
      <input className={styles.input} aria-invalid={invalid || undefined} {...rest} />
      {trailing}
    </div>
  );
}
