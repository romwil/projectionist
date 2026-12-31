import { forwardRef } from "react";
import { codeDigits } from "../../lib/ownerCode";

type Props = {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  onFull?: (value: string) => void;
  disabled?: boolean;
  invalid?: boolean;
  testId: string;
};

/**
 * Six boxes over one real input, so a paste, a password manager and a phone's
 * "From Messages" suggestion all fill the whole code.
 */
const CodeDigits = forwardRef<HTMLInputElement, Props>(function CodeDigits(
  { id, label, value, onChange, onFull, disabled, invalid, testId },
  ref,
) {
  return (
    <div className="oc-digits" data-invalid={invalid ? "true" : undefined}>
      <input
        ref={ref}
        id={id}
        className="oc-digits-input"
        type="text"
        inputMode="numeric"
        autoComplete="one-time-code"
        aria-label={label}
        aria-invalid={Boolean(invalid)}
        value={value}
        disabled={disabled}
        data-testid={testId}
        onChange={(event) => {
          const next = codeDigits(event.target.value);
          onChange(next);
          if (next.length === 6 && next !== value) onFull?.(next);
        }}
      />
      {Array.from({ length: 6 }, (_, index) => (
        <span
          key={index}
          className="oc-digit"
          data-next={index === Math.min(value.length, 5) ? "true" : undefined}
          aria-hidden="true"
        >
          {value[index] || ""}
        </span>
      ))}
    </div>
  );
});

export default CodeDigits;
