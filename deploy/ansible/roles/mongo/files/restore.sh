#!/usr/bin/env bash
# Replaces the application database with a dump written by howl2go-mongo-backup or the server's copy.
set -euo pipefail
dump="${1:?Pass the dump file}"
[[ -f "$dump" && -s "$dump" ]] || { echo "No dump at $dump" >&2; exit 2; }
gzip -t "$dump" || { echo "$dump is not a complete gzip archive" >&2; exit 2; }
docker exec -i howl2go-mongo sh -c '
  set -e
  umask 077
  config=$(mktemp)
  trap "rm -f $config" EXIT
  printf "password: \"%s\"\n" "$MONGO_INITDB_ROOT_PASSWORD" > "$config"
  mongorestore --quiet --username "$MONGO_INITDB_ROOT_USERNAME" --authenticationDatabase admin --config "$config" \
    --nsInclude "howl2go.*" --drop --archive --gzip' < "$dump"
echo RESTORED
