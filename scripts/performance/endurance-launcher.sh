#!/usr/bin/env bash
# Installed by the operator, root-owned, outside any runner checkout.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
[[ $# == 0 ]] || { echo 'No arguments accepted' >&2; exit 2; }
base=/var/lib/howl2go-performance
trusted=/opt/howl2go-performance/trusted
[[ $(id -u) == 0 ]] || { echo 'The fixed launcher must run as root' >&2; exit 1; }
[[ -d "$trusted/.git" && ! -L "$trusted/.git" && -f "$base/private/environment.json" ]] || exit 1
# Both code and configuration must stay outside the runner's write authority.
[[ -z $(find "$trusted" "$base/private" -xdev \( ! -user root -o -perm /022 -o -type l \) -print -quit) ]] || exit 1
[[ -z $(find "$base/private" -perm /077 -print -quit) ]] || exit 1
[[ $(stat -c %u /opt/howl2go-performance/trusted.sha256) == 0 ]] || exit 1
[[ -z $(find /opt/howl2go-performance/trusted.sha256 -perm /022 -print) ]] || exit 1
cd "$trusted"
sha256sum --status -c /opt/howl2go-performance/trusted.sha256
umask 077
# Keep ownership beyond the runner job until restoration and export have finished.
exec 9>"$base/launch.lock"
flock -n 9 || { echo 'An endurance invocation still owns the host' >&2; exit 1; }
job="$(date -u +%Y%m%dT%H%M%SZ)-$$"
mkdir -p "$base/jobs" "$base/public"
chmod 755 "$base" "$base/public"
output="$base/jobs/$job"
child=''
finish() {
  status=$?
  trap - EXIT
  if [[ -d "$output" ]]; then
    /usr/bin/python3 "$trusted/scripts/performance/export_endurance.py" "$output" "$base/public/$job" || status=1
    chmod -R a+rX "$base/public/$job" || status=1
    if [[ -f "$base/public/$job/summary.json" ]]; then
      printf '%s\n' "$base/public/$job"
    fi
  fi
  exit "$status"
}
cancel() {
  trap '' INT TERM HUP
  if [[ -n "$child" ]]; then
    kill -TERM "$child" 2>/dev/null || true
    wait "$child" || true
  fi
  exit 130
}
trap finish EXIT
trap cancel INT TERM HUP
setsid timeout --signal=TERM --kill-after=300 19800 \
  /usr/bin/python3 "$trusted/scripts/performance/endurance.py" \
  --config "$base/private/environment.json" --output "$output" --execute-staging >"$base/jobs/$job.log" 2>&1 &
child=$!
# stdin is a pipe held only by the unprivileged client. SIGKILL closes it even
# when the runner cannot signal root processes. No heartbeat means restore now.
while kill -0 "$child" 2>/dev/null; do
  heartbeat=''
  if ! IFS= read -r -t 20 heartbeat || [[ "$heartbeat" != PING ]]; then
    cancel
  fi
done
status=0
wait "$child" || status=$?
exit "$status"
