/** Admin → Connections overview cards (design/boards/settings-admin/admin-connections). */

type Bag = Record<string, any>;

export type ConnectionTone = "ok" | "warn" | "err" | "mut";

export type ConnectionAction =
  | { kind: "test"; label: string; service: string }
  | { kind: "link"; label: string; to: string }
  | { kind: "sheet"; label: string; sheet: string };

export type ConnectionCard = {
  id: string;
  icon: string;
  name: string;
  tone: ConnectionTone;
  status: string;
  rows: [string, string][];
  actions: ConnectionAction[];
};

function secretSaved(settings: Bag, field: string): boolean {
  return Boolean(settings?.[`${field}_set`] || settings?.[`${field}_source`] === "env");
}

function hostOf(url: unknown): string {
  const text = String(url || "").trim();
  if (!text) return "";
  try {
    return new URL(text).host;
  } catch {
    return text;
  }
}

/** Connected when a test passed, Needs a look when the last test failed, Not tested otherwise. */
export function connectionState(
  configured: boolean,
  certified: boolean,
  lastTest?: string,
): { tone: ConnectionTone; status: string } {
  if (!configured) return { tone: "mut", status: "Not set up" };
  if (lastTest === "error") return { tone: "err", status: "Needs a look" };
  if (certified || lastTest === "success") return { tone: "ok", status: "Connected" };
  return { tone: "warn", status: "Not tested" };
}

const LLM_LOCAL = new Set(["ollama", "lmstudio", "local"]);

export function buildConnectionCards(
  settings: Bag,
  certifications: Bag = {},
  testResults: Bag = {},
): ConnectionCard[] {
  const s = settings || {};
  const state = (id: string, configured: boolean) =>
    connectionState(configured, Boolean(certifications?.[id]?.certified), testResults?.[id]?.state);

  const plexConfigured = Boolean(String(s.plex_url || "").trim()) && secretSaved(s, "plex_token");
  const radarrConfigured = Boolean(String(s.radarr_url || "").trim()) && secretSaved(s, "radarr_api_key");
  const sonarrConfigured = Boolean(String(s.sonarr_url || "").trim()) && secretSaved(s, "sonarr_api_key");
  const llmProvider = String(s.llm_provider || "").trim();
  const llmConfigured =
    Boolean(llmProvider) && (LLM_LOCAL.has(llmProvider) || secretSaved(s, "llm_api_key"));
  const osUser = String(s.opensubtitles_username || "").trim();
  const tautulliConfigured =
    Boolean(String(s.tautulli_url || "").trim()) && secretSaved(s, "tautulli_api_key");
  const mail = s.mail || {};
  const mailOn = Boolean(mail.enabled) && mail.provider && mail.provider !== "off";
  const apprise = s.apprise || {};
  const pushOn =
    Boolean(apprise.enabled) &&
    Boolean(apprise.configured ?? (apprise.urls_set || apprise.config_set));

  return [
    {
      id: "plex",
      icon: "play_circle",
      name: "Plex",
      ...state("plex", plexConfigured),
      rows: [["Server", hostOf(s.plex_url) || "—"]],
      actions: [
        { kind: "link", label: "Libraries", to: "/admin/library/plex" },
        { kind: "test", label: "Test", service: "plex" },
        { kind: "sheet", label: "Manage", sheet: "plex" },
      ],
    },
    {
      id: "radarr",
      icon: "movie",
      name: "Radarr",
      ...state("radarr", radarrConfigured),
      rows: [["Server", hostOf(s.radarr_url) || "—"]],
      actions: [
        { kind: "test", label: "Test", service: "radarr" },
        { kind: "sheet", label: radarrConfigured ? "Manage" : "Set up", sheet: "radarr" },
      ],
    },
    {
      id: "sonarr",
      icon: "movie",
      name: "Sonarr",
      ...state("sonarr", sonarrConfigured),
      rows: [["Server", hostOf(s.sonarr_url) || "—"]],
      actions: [
        { kind: "test", label: "Test", service: "sonarr" },
        { kind: "sheet", label: sonarrConfigured ? "Manage" : "Set up", sheet: "sonarr" },
      ],
    },
    {
      id: "tmdb",
      icon: "movie",
      name: "TMDB",
      ...(s.tmdb_enabled
        ? state("tmdb", secretSaved(s, "tmdb_api_key"))
        : { status: "Off", tone: "mut" as const }),
      rows: [
        ["Used for", "Titles you don’t own: pictures and search"],
        ["Key", secretSaved(s, "tmdb_api_key") ? "Saved" : "None"],
      ],
      actions: [
        { kind: "test", label: "Test", service: "tmdb" },
        {
          kind: "sheet",
          label: secretSaved(s, "tmdb_api_key") ? "Manage" : "Set up",
          sheet: "tmdb",
        },
      ],
    },
    {
      id: "opensubtitles",
      icon: "subtitles",
      name: "OpenSubtitles",
      ...state("opensubtitles", secretSaved(s, "opensubtitles_api_key")),
      rows: [["Account", osUser ? `${osUser} · signed in` : "Key only"]],
      actions: [
        { kind: "test", label: "Test", service: "opensubtitles" },
        { kind: "sheet", label: "Manage", sheet: "opensubtitles" },
      ],
    },
    {
      id: "fanart",
      icon: "movie",
      name: "Fanart.tv",
      ...state("fanart", secretSaved(s, "fanart_api_key")),
      rows: [["Key", secretSaved(s, "fanart_api_key") ? "Saved" : "None"]],
      actions: [
        { kind: "test", label: "Test", service: "fanart" },
        {
          kind: "sheet",
          label: secretSaved(s, "fanart_api_key") ? "Replace key" : "Add key",
          sheet: "fanart",
        },
      ],
    },
    {
      id: "tautulli",
      icon: "play_circle",
      name: "Tautulli",
      ...state("tautulli", tautulliConfigured),
      rows: [["Server", hostOf(s.tautulli_url) || "—"]],
      actions: [
        { kind: "test", label: "Test", service: "tautulli" },
        { kind: "sheet", label: tautulliConfigured ? "Manage" : "Set up", sheet: "tautulli" },
      ],
    },
    {
      id: "mail",
      icon: "mail",
      name: "Mail",
      tone: mailOn ? "ok" : "mut",
      status: mailOn ? "Connected" : "Not set up",
      rows: mailOn
        ? [
            [
              "Sends with",
              [mail.provider === "resend" ? "Resend" : "SMTP", mail.from_email]
                .filter(Boolean)
                .join(" · "),
            ],
          ]
        : [["Used for", "Invites, the weekly letter and household messages"]],
      actions: mailOn
        ? [
            { kind: "link", label: "Send a test", to: "/admin/letters/email" },
            { kind: "link", label: "Manage", to: "/admin/letters/email" },
          ]
        : [{ kind: "link", label: "Set up", to: "/admin/letters/email" }],
    },
    {
      id: "llm",
      icon: "auto_awesome",
      name: "Language model",
      ...state("llm", llmConfigured),
      rows: [["Provider", [llmProvider, s.llm_model].filter(Boolean).join(" · ") || "—"]],
      actions: [
        { kind: "test", label: "Test", service: "llm" },
        { kind: "sheet", label: "Manage", sheet: "llm" },
      ],
    },
    {
      id: "apprise",
      icon: "notifications",
      name: "Push (Apprise)",
      tone: pushOn ? "ok" : "mut",
      status: pushOn ? "Connected" : "Not set up",
      rows: [["Used for", "Phone notifications for the household"]],
      actions: [{ kind: "link", label: pushOn ? "Manage" : "Set up", to: "/admin/letters/email" }],
    },
  ];
}

export function connectionsStatusLine(cards: ConnectionCard[]): string {
  const connected = cards.filter((card) => card.status === "Connected").length;
  const look = cards.filter((card) => card.status === "Needs a look").length;
  if (look) {
    return look === 1
      ? "One service needs a look. Open it to test the key."
      : `${look} services need a look. Open each one to test the key.`;
  }
  if (connected === cards.length) return "Every listed service is connected.";
  if (connected === 0) return "No listed service is connected yet.";
  return `${connected} of ${cards.length} listed services are connected.`;
}
