#!/usr/bin/env bash
# Builds the backend and frontend images from one commit and pushes them, tagged with the full commit SHA.
# Usage: build-images.sh <registry> [commit]
# registry is where the images go, such as ghcr.io/<owner>. Log in with docker login first.
# Only committed files are built, so local edits never end up in an image. A tag that is already in the
# registry is left alone, so one SHA always means one image. Run one build per commit at a time.
set -euo pipefail
source "$(dirname "$0")/helpers.sh"

(( $# >= 1 && $# <= 2 )) || fail "usage: build-images.sh <registry> [commit]"
registry="$1"
commit="${2:-HEAD}"
# Image names must be lowercase
[[ "$registry" =~ ^[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:[0-9]+)?(/[a-z0-9]([a-z0-9._-]*[a-z0-9])?)*$ ]] \
  || fail "registry must be lowercase, like ghcr.io/owner, got '$registry'"
[[ "$commit" =~ ^[A-Za-z0-9][A-Za-z0-9._/-]*$ ]] || fail "commit must be a commit, branch or tag name, got '$commit'"
# git archive takes paths from the top of the repository
top="$(git -C "$(dirname "$0")" rev-parse --show-toplevel 2>/dev/null)" || fail "build-images.sh must run from a clone of the repository"
cd "$top"
sha="$(git rev-parse --verify --quiet "$commit^{commit}")" || fail "'$commit' is not a commit in this repository"

# Labels let anyone see which commit and repository an image came from. GHCR also uses the source
# label to link the package to the repository. Only GITHUB_REPOSITORY (owner/repo) is used, so a
# remote URL with a token in it can never end up in an image.
source_url=""
if [[ "${GITHUB_REPOSITORY:-}" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]]; then
  source_url="https://github.com/$GITHUB_REPOSITORY"
fi

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
git archive "$sha" app/Howl2Go_backend app/Howl2Go_frontend | tar -x -C "$work"
# docker.exe on Windows needs a Windows path, even when Git Bash's path conversion is turned off
context="$work"
command -v cygpath >/dev/null && context="$(cygpath -m "$work")"

# Prints the digest the registry has for an image and returns 0, or returns 1 when the registry
# clearly says it's not there. Any other error (no login, registry down) returns 2, so an existing
# tag is never pushed over by mistake.
registry_digest() {
  local out
  if out="$(docker buildx imagetools inspect "$1" --format '{{json .Manifest.Digest}}' 2>&1)"; then
    tr -d '"' <<< "$out"
  elif grep -q ': not found$' <<< "$out"; then
    return 1
  else
    echo "[$(basename "$0")] ERROR: could not check whether $1 is in the registry: $out" >&2
    return 2
  fi
}

for component in backend frontend; do
  image="$registry/howl2go-$component:$sha"
  found=0
  digest="$(registry_digest "$image")" || found=$?
  if [ "$found" = 0 ]; then
    log "$image is already in the registry ($digest), not rebuilt"
    continue
  fi
  [ "$found" = 1 ] || exit 1
  log "building $image"
  docker build --platform linux/amd64 \
    --label "org.opencontainers.image.revision=$sha" \
    ${source_url:+--label "org.opencontainers.image.source=$source_url"} \
    -t "$image" "$context/app/Howl2Go_$component"
  docker push "$image" >/dev/null || fail "could not push $image"
  digest="$(registry_digest "$image")" || fail "$image is not in the registry after the push"
  log "pushed $image ($digest)"
done
