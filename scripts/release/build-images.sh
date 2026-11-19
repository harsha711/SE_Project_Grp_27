#!/usr/bin/env bash
# Builds the backend and frontend images from one commit, scans them and pushes them, tagged with the full
# commit SHA.
# Usage: build-images.sh <registry> [commit]
# registry is where the images go, such as ghcr.io/<owner>. Log in with docker login first.
# Only committed files are built, so local edits never end up in an image. A tag that is already in the
# registry is left alone, so one SHA always means one image. Run one build per commit at a time.
# Nothing is pushed unless both images pass the scan: no critical vulnerabilities that have a fix.
# A component with the same files as in a parent commit that has an image gets that image under the new
# tag instead of a build. Check out at least two commits deep (fetch-depth: 2) for that.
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

# Pinned by digest as well as version, so a re-pushed tag can't change the scanner without a commit.
# The digest is the multi-arch index from `docker buildx imagetools inspect aquasec/trivy:0.76.2`.
trivy_image="aquasec/trivy:0.76.2@sha256:8f6bb947dbc528902e11f2f5be52f7b519f6a39d5d148f41166f2040499768fb"

# Trivy reads a saved copy of the image, so its container gets no access to Docker itself. The
# vulnerability database stays in the trivy-cache volume between runs.
run_trivy() {
  MSYS_NO_PATHCONV=1 docker run --rm -v trivy-cache:/root/.cache/ -v "$context:/scan:ro" "$trivy_image" \
    image --quiet --input /scan/scan.tar --ignore-unfixed --format table "$@"
}

# Lists the high and critical vulnerabilities that have a fix, and fails on any critical one. Trivy exits 1
# when it can't scan, so findings get exit code 3 to tell the two apart. Both stop the build.
scan_image() {
  local report status=0
  docker save "$1" -o "$context/scan.tar" || fail "could not save $1 for the scan"
  report="$(run_trivy --severity HIGH,CRITICAL)" || fail "could not scan $1"
  printf '%s\n' "$report"
  # Indented by four spaces, so the summary shows the table as a code block
  if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
    printf '### Scan of %s\n\n    %s\n\n' "$1" "${report//$'\n'/$'\n    '}" >> "$GITHUB_STEP_SUMMARY"
  fi
  run_trivy --severity CRITICAL --exit-code 3 >/dev/null || status=$?
  rm -f "$work/scan.tar"
  case "$status" in
    0) log "$1 has no critical vulnerabilities with a fix" ;;
    3) fail "$1 has critical vulnerabilities with a fix (listed above), nothing pushed" ;;
    *) fail "could not scan $1" ;;
  esac
}

# Prints the image a parent commit has in the registry when the component's files are the same in both
# commits, so a merge into main reuses the image built and scanned on the release branch.
parent_image() {
  local parent from found
  # A shallow clone has no parents to compare with, so everything is built
  for parent in $(git rev-parse "$sha^@"); do
    git diff --quiet "$parent" "$sha" -- "app/Howl2Go_$1" || continue
    from="$registry/howl2go-$1:$parent"
    found=0
    registry_digest "$from" >/dev/null || found=$?
    [ "$found" = 0 ] && { echo "$from"; return 0; }
    [ "$found" = 1 ] || exit 1
  done
}

# Both images are built and scanned before either is pushed, so a failure leaves the registry unchanged
to_push=()
to_reuse=()
for component in backend frontend; do
  image="$registry/howl2go-$component:$sha"
  found=0
  digest="$(registry_digest "$image")" || found=$?
  if [ "$found" = 0 ]; then
    log "$image is already in the registry ($digest), not rebuilt"
    continue
  fi
  [ "$found" = 1 ] || exit 1
  from="$(parent_image "$component")"
  if [ -n "$from" ]; then
    log "$component is unchanged since $from, reusing that image"
    to_reuse+=("$from $image")
    continue
  fi
  log "building $image"
  docker build --platform linux/amd64 \
    --label "org.opencontainers.image.revision=$sha" \
    ${source_url:+--label "org.opencontainers.image.source=$source_url"} \
    -t "$image" "$context/app/Howl2Go_$component"
  scan_image "$image"
  to_push+=("$image")
done

for image in "${to_push[@]}"; do
  docker push "$image" >/dev/null || fail "could not push $image"
  digest="$(registry_digest "$image")" || fail "$image is not in the registry after the push"
  log "pushed $image ($digest)"
done

# A second tag on the same image in the registry, nothing is rebuilt or downloaded
for pair in "${to_reuse[@]}"; do
  from="${pair% *}"
  image="${pair#* }"
  docker buildx imagetools create --tag "$image" "$from" >/dev/null || fail "could not tag $from as $image"
  digest="$(registry_digest "$image")" || fail "$image is not in the registry after tagging it"
  log "tagged $image ($digest), the image of $from"
done
