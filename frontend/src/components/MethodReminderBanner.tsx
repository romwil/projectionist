import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, getAuthMe } from "../api/client";

type Reminder = {
  needed?: boolean;
  skippable?: boolean;
  sentence?: string;
};

export default function MethodReminderBanner() {
  const [reminder, setReminder] = useState<Reminder | null>(null);

  useEffect(() => {
    getAuthMe()
      .then((body) => {
        const next = body?.user?.add_another_method;
        setReminder(next && next.needed ? next : null);
      })
      .catch(() => setReminder(null));
  }, []);

  if (!reminder?.needed) return null;

  return (
    <div className="method-reminder" data-testid="method-reminder" role="status">
      <p>{reminder.sentence}</p>
      <Link to="/settings/devices">Add a passkey or a password</Link>
      {reminder.skippable ? (
        <button
          type="button"
          className="ghost"
          data-testid="method-reminder-skip"
          onClick={() => {
            void api("/me/method-reminder/skip", { method: "POST", body: "{}" }).then(() =>
              setReminder(null),
            );
          }}
        >
          Not now
        </button>
      ) : null}
    </div>
  );
}
