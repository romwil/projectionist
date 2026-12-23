import { useRef, type KeyboardEvent } from "react";

type Option<T extends string> = { value: T; label: string };

type SegmentedProps<T extends string> = {
  label: string;
  value: T;
  options: Option<T>[];
  onChange: (value: T) => void;
  testId: string;
};

/** A radio group drawn as a pill: arrows move and select, Tab leaves it. */
export function LibrarySegmented<T extends string>({
  label,
  value,
  options,
  onChange,
  testId,
}: SegmentedProps<T>) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);

  function onKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    let next = -1;
    if (event.key === "ArrowRight" || event.key === "ArrowDown") next = (index + 1) % options.length;
    if (event.key === "ArrowLeft" || event.key === "ArrowUp") next = (index - 1 + options.length) % options.length;
    if (event.key === "Home") next = 0;
    if (event.key === "End") next = options.length - 1;
    if (next < 0) return;
    event.preventDefault();
    onChange(options[next].value);
    refs.current[next]?.focus();
  }

  return (
    <div className="lib-lseg" role="radiogroup" aria-label={label} data-testid={testId}>
      {options.map((option, index) => {
        const on = option.value === value;
        return (
          <button
            key={option.value || "any"}
            ref={(node) => {
              refs.current[index] = node;
            }}
            type="button"
            role="radio"
            aria-checked={on}
            tabIndex={on ? 0 : -1}
            className={`lib-lseg-option${on ? " is-on" : ""}`}
            data-testid={`${testId}-${option.value || "any"}`}
            onClick={() => onChange(option.value)}
            onKeyDown={(event) => onKeyDown(event, index)}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}

type SelectProps = {
  label: string;
  value: string;
  options: Option<string>[];
  /** What the closed control reads when nothing is set ("Genre"). */
  placeholder: string;
  onChange: (value: string) => void;
  testId: string;
};

/**
 * A dropdown that is a real <select> underneath. A set filter reads
 * "Genre: Noir", gets an amber edge and a clear ×.
 */
export function LibrarySelect({ label, value, options, placeholder, onChange, testId }: SelectProps) {
  const current = options.find((option) => option.value === value);
  const set = Boolean(value);
  const text = set ? `${placeholder}: ${current?.label || value}` : placeholder;
  const list = set && !current ? [{ value, label: value }, ...options] : options;
  return (
    <span className={`lib-dd${set ? " is-set" : ""}`} data-testid={testId}>
      <span className="lib-dd-face" aria-hidden="true">
        <span className="lib-dd-text">{text}</span>
        {set ? null : <span className="material-symbols-outlined lib-dd-chevron">expand_more</span>}
      </span>
      <select
        className="lib-dd-native"
        aria-label={label}
        value={value}
        data-testid={`${testId}-select`}
        onChange={(event) => onChange(event.target.value)}
      >
        <option value="">{`Any ${placeholder.toLowerCase()}`}</option>
        {list.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
      {set ? (
        <button
          type="button"
          className="lib-dd-clear"
          aria-label={`Clear ${label.toLowerCase()}`}
          data-testid={`${testId}-clear`}
          onClick={() => onChange("")}
        >
          <span className="material-symbols-outlined" aria-hidden="true">
            close
          </span>
        </button>
      ) : null}
    </span>
  );
}
