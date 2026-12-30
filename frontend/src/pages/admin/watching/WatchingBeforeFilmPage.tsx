import { useEffect, useState } from "react";
import { getAdminPreroll } from "../../../api/client";
import AdminStatusStrip from "../../../components/admin/AdminStatusStrip";
import { PrerollPlayCard } from "../../../components/settings/PrerollAdminCards";
import SettingsPageHeader from "../../../components/settings/SettingsPageHeader";

type PrerollBody = {
  play?: { enabled?: boolean };
  status?: { folder?: string; files_readable?: number; files_found?: number };
};

/** Watching → Before the film: Play pre-rolls only. Live has its own switch. */
export default function WatchingBeforeFilmPage() {
  const [line, setLine] = useState("Checking the pre-roll folder.");

  useEffect(() => {
    let live = true;
    getAdminPreroll()
      .then((payload) => {
        if (!live) return;
        const body = payload as PrerollBody;
        const on = body.play?.enabled !== false;
        const readable = Number(body.status?.files_readable) || 0;
        const found = Number(body.status?.files_found) || 0;
        const folder = String(body.status?.folder || "").trim();
        if (!on) {
          setLine("Play pre-rolls are off. A film starts with no trailer.");
          return;
        }
        if (!folder) {
          setLine("Play pre-rolls are on, and no preroll folder is mounted.");
          return;
        }
        setLine(`Play pre-rolls are on. ${readable} of ${found} clips readable in ${folder}.`);
      })
      .catch(() => {
        if (live) setLine("Couldn’t read the pre-roll folder.");
      });
    return () => {
      live = false;
    };
  }, []);

  return (
    <div className="settings-stack" data-testid="watching-before-the-film">
      <SettingsPageHeader title="Before the film" testId="watching-before-the-film-header">
        Trailers that play before a film starts from the beginning. A resumed film never gets one.
      </SettingsPageHeader>
      <AdminStatusStrip testId="watching-before-the-film-status">{line}</AdminStatusStrip>
      <PrerollPlayCard />
    </div>
  );
}
