#!/usr/bin/env bash
# Dumps the application database into a root-only directory and keeps the newest dumps.
set -euo pipefail
dir="${1:?Pass the backup directory}"
keep="${2:?Pass how many dumps to keep}"
[[ "$keep" =~ ^[1-9][0-9]*$ ]] || { echo "Invalid count: $keep" >&2; exit 2; }
umask 077
mkdir -p "$dir"
# Each run writes its own file, so a run started by hand during the timer's can't rename the other's unfinished dump.
partial="$(mktemp "$dir/.partial.XXXXXX")"
trap 'rm -f "$partial"' EXIT
# The password comes from the container's own environment and goes to mongodump in a file, never as an argument.
docker exec howl2go-mongo sh -c '
  set -e
  umask 077
  config=$(mktemp)
  trap "rm -f $config" EXIT
  printf "password: \"%s\"\n" "$MONGO_INITDB_ROOT_PASSWORD" > "$config"
  mongodump --quiet --username "$MONGO_INITDB_ROOT_USERNAME" --authenticationDatabase admin --config "$config" \
    --db howl2go --archive --gzip' > "$partial"
# Renamed only once complete, so a failed dump never counts as one of the kept ones.
name="howl2go-$(date -u +%Y%m%dT%H%M%SZ).archive.gz"
mv "$partial" "$dir/$name"
find "$dir" -maxdepth 1 -name 'howl2go-*.archive.gz' | sort -r | tail -n +"$((keep + 1))" | xargs -r rm -f --
echo "$dir/$name"
