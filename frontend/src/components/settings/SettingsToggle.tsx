type SettingsToggleProps = {
  checked?: boolean;
  disabled?: boolean;
  onChange?: (checked: boolean) => void;
  label?: React.ReactNode;
  hideLabel?: boolean;
  help?: React.ReactNode;
  testId?: string;
  id?: string;
};

/** Accessible toggle switch for Settings boolean prefs. */
export default function SettingsToggle({
  checked,
  disabled,
  onChange,
  label,
  hideLabel = false,
  help,
  testId,
  id,
}: SettingsToggleProps) {
  const inputId = id || testId;
  return (
    <div
      className={hideLabel ? "settings-toggle-field settings-toggle-field--compact" : "settings-toggle-field"}
      data-testid={testId}
    >
      <label
        className={hideLabel ? "settings-switch settings-switch--compact" : "settings-switch"}
        htmlFor={inputId}
      >
        <input
          id={inputId}
          type="checkbox"
          role="switch"
          checked={Boolean(checked)}
          disabled={disabled}
          onChange={(event) => onChange?.(event.target.checked)}
        />
        <span className="settings-switch-track" aria-hidden="true" />
        <span className={hideLabel ? "settings-switch-label sr-only" : "settings-switch-label"}>
          {label}
        </span>
      </label>
      {help ? <p className="field-help settings-toggle-help">{help}</p> : null}
    </div>
  );
}
