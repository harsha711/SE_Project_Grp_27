#!/usr/bin/env bash
# Replaces the application database with a dump written by howl2go-mongo-backup or the server's copy.
set -euo pipefail
dump="${1:?Pass the dump file}"
[[ -f "$dump" && -s "$dump" ]] || { echo "No dump at $dump" >&2; exit 2; }
gzip -t "$dump" || { echo "$dump is not a complete gzip archive" >&2; exit 2; }

# Restores the dump's howl2go collections inside the container; extra arguments go to mongorestore.
# The password reaches mongorestore in a file and the mongo shell on stdin, never as an argument.
restore() {
  docker exec -i howl2go-mongo sh -c '
    set -e
    umask 077
    config=$(mktemp)
    trap "rm -f $config" EXIT
    printf "password: \"%s\"\n" "$MONGO_INITDB_ROOT_PASSWORD" > "$config"
    mongorestore --quiet --username "$MONGO_INITDB_ROOT_USERNAME" --authenticationDatabase admin --config "$config" \
      --nsInclude "howl2go.*" --drop --archive --gzip "$@"' sh "$@" < "$dump"
}
# No -i: the pipe is inside the container, and -i would read whatever the caller has on stdin, such as a script.
drop_check_copy() {
  docker exec howl2go-mongo sh -c '
    printf "if (!db.getSiblingDB(\"admin\").auth(\"%s\", \"%s\")) quit(3); db.getSiblingDB(\"howl2go_restore_check\").dropDatabase();\n" \
      "$MONGO_INITDB_ROOT_USERNAME" "$MONGO_INITDB_ROOT_PASSWORD" | mongo --quiet --norc >/dev/null' ||
    echo "Could not drop the howl2go_restore_check database; drop it by hand" >&2
}

# gzip -t can't tell a damaged archive inside a valid gzip stream. A full restore into a separate database can, and
# --drop would otherwise empty a live collection before finding out.
trap drop_check_copy EXIT
restore --nsFrom 'howl2go.*' --nsTo 'howl2go_restore_check.*' ||
  { echo "$dump could not be restored; the howl2go database was left as it was" >&2; exit 1; }
restore
echo RESTORED
