#!/bin/sh
set -e

# If running as root (normal Docker), fix /config ownership when needed and drop privileges.
# This handles existing installs where /config was owned by root from pre-1.7.3
# containers that used USER root. UID/GID stay 1000 across the curatorx→projectionist
# username rename so bind-mounted appdata ownership remains valid.
#
# H7: skip a full recursive chown when /config is already UID/GID 1000.
# Unconditional chown -R on every start rewrites large databases. A file inside
# that directory can still be root-owned: docker exec defaults to root, and
# sqlite3.connect on a missing path creates a 0-byte file before any write.
# That stray file is chowned on its own and named in a warning. This script
# never creates a database file.
#
# This script never writes settings.json. It only repairs ownership, then
# drops to uid 1000. Settings migrations run in the app after that drop.
#
# The stray-file sweep skips the app's own regenerable cache trees (engine
# session scratch, probe and location caches, subtitles, trickplay, art and
# poster caches). Only the app writes there, as uid 1000, and on a big library
# they hold most of /config: on an Unraid user share (FUSE) a cold walk of
# all of them took about 3 minutes before the app could log its startup
# line, and the 1.57.0 rollout timed out waiting. A root-owned file inside one
# of those trees costs one cache entry, not startup. Set
# PROJECTIONIST_OWNERSHIP_SWEEP=full to walk everything.
#
# Tests set PROJECTIONIST_CONFIG_DIR. The container uses /config.
config_dir="${PROJECTIONIST_CONFIG_DIR:-/config}"
sweep_mode="${PROJECTIONIST_OWNERSHIP_SWEEP:-fast}"

# A mounted Docker socket is root on the host, and this image never uses one.
if [ -S /var/run/docker.sock ]; then
    echo "projectionist: warning: a Docker socket is mounted at /var/run/docker.sock. Projectionist does not use it. Remove that mount." >&2
fi

# Scratch folder for SQLite (SQLITE_TMPDIR in the Dockerfile). Without it SQLite
# falls back to /tmp, which may be too small to compact a large database.
sqlite_tmp="${SQLITE_TMPDIR:-}"
if [ -n "$sqlite_tmp" ] && [ ! -d "$sqlite_tmp" ]; then
    mkdir -p "$sqlite_tmp" 2>/dev/null || echo "projectionist: warning: could not create ${sqlite_tmp}" >&2
    if [ "$(id -u)" = "0" ] && [ -d "$sqlite_tmp" ]; then
        chown projectionist:projectionist "$sqlite_tmp"
    fi
fi

if [ "$(id -u)" = "0" ]; then
    cfg_uid="$(stat -c '%u' "$config_dir" 2>/dev/null || echo 0)"
    cfg_gid="$(stat -c '%g' "$config_dir" 2>/dev/null || echo 0)"
    if [ "$cfg_uid" != "1000" ] || [ "$cfg_gid" != "1000" ]; then
        echo "projectionist: fixing ownership of ${config_dir} (uid ${cfg_uid}, gid ${cfg_gid})" >&2
        chown -R projectionist:projectionist "$config_dir"
    else
        stray="$(mktemp)"
        if [ "$sweep_mode" = "full" ]; then
            find "$config_dir" ! -user 1000 > "$stray" 2>/dev/null || true
        else
            # A pruned directory is still listed when the directory itself is
            # not uid 1000; only its contents are skipped.
            find "$config_dir" \( \
                    -path "$config_dir/engine/sessions" -o \
                    -path "$config_dir/engine/probes" -o \
                    -path "$config_dir/engine/locations" -o \
                    -path "$config_dir/live_ota/sessions" -o \
                    -path "$config_dir/subtitles" -o \
                    -path "$config_dir/trickplay" -o \
                    -path "$config_dir/library-art-cache" -o \
                    -path "$config_dir/theater-poster-cache" \
                \) -prune ! -user 1000 -print \
                -o ! -user 1000 -print > "$stray" 2>/dev/null || true
        fi
        while IFS= read -r path; do
            [ -n "$path" ] || continue
            echo "projectionist: fixing ownership of ${path}" >&2
            chown projectionist:projectionist "$path"
        done < "$stray"
        rm -f "$stray"
    fi
    exec gosu projectionist "$@"
fi

# Already non-root (e.g. Kubernetes with runAsUser) — run directly
exec "$@"
