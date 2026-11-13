#!/usr/bin/env bash
set -euo pipefail
source_dir="${1:?Pass the absolute revision directory}"
test -f "$source_dir/deploy/staging/deploy.sh"
revision="${source_dir##*/}"
state_dir="${source_dir%/*}"
# shortcut: the marker assumes image stores survive; remove it after resetting Docker or K3s.
if [[ -f "$state_dir/deployed-revision" ]] &&
   [[ "$(cat "$state_dir/deployed-revision")" == "$revision" ]]; then
  exit 0
fi

# The store is about to hold other images; a stale marker would let a later rerun skip rebuilding.
rm -f "$state_dir/deployed-revision"
# Staging deploys the revision tag; :dev stays for production's first setup until releases have tags (#80).
docker build -t "howl2go-backend:$revision" -t howl2go-backend:dev "$source_dir/app/Howl2Go_backend"
docker build -t "howl2go-frontend:$revision" -t howl2go-frontend:dev "$source_dir/app/Howl2Go_frontend"
# pipefail keeps a failed export from being mistaken for a successful import.
docker save "howl2go-backend:$revision" howl2go-backend:dev "howl2go-frontend:$revision" howl2go-frontend:dev |
  k3s ctr images import -
echo IMAGES_IMPORTED
