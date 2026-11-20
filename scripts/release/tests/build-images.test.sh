#!/usr/bin/env bash
# Tests build-images.sh with a fake docker: nothing is built, scanned or pushed for real.
# Usage: bash scripts/release/tests/build-images.test.sh
script="$(cd "$(dirname "$0")/.." && pwd)/build-images.sh"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin"
passed=0
failed=0

expect() {
  if [ "$2" = "$3" ]; then
    passed=$((passed + 1))
    printf 'ok    %s\n' "$1"
  else
    failed=$((failed + 1))
    printf 'FAIL  %s: wanted %s, got %s\n' "$1" "$2" "$3"
  fi
}

# The fake logs every call to $tmp/calls. Images it has "pushed" are listed in $tmp/registry.
# FAKE_IN_REGISTRY lists images already there, FAKE_INSPECT=error makes the registry check fail
# (FAKE_INSPECT_ERROR for the images it lists only), FAKE_CREATE sets the exit code of tagging an image,
# FAKE_SAVE sets the exit code of docker save, and FAKE_REPORT_<component> / FAKE_CRITICAL_<component>
# set the exit codes of the two Trivy runs for that component.
cat > "$tmp/bin/docker" <<'EOF'
#!/usr/bin/env bash
echo "$*" >> "$FAKE_DIR/calls"
case "$1" in
  buildx)
    if [ "$3" = create ]; then
      [ "${FAKE_CREATE:-0}" = 0 ] || exit "$FAKE_CREATE"
      echo "$5" >> "$FAKE_DIR/registry"
      exit 0
    fi
    image="$4"
    [ "${FAKE_INSPECT:-}" = error ] && { echo "denied: not logged in"; exit 1; }
    [[ " ${FAKE_INSPECT_ERROR:-} " == *" $image "* ]] && { echo "denied: not logged in"; exit 1; }
    if grep -qxF "$image" "$FAKE_DIR/registry" 2>/dev/null || [[ " ${FAKE_IN_REGISTRY:-} " == *" $image "* ]]; then
      echo '"sha256:1111"'
    else
      echo "ERROR: $image: not found"
      exit 1
    fi ;;
  build) exit 0 ;;
  save)
    [ "${FAKE_SAVE:-0}" = 0 ] || exit "$FAKE_SAVE"
    echo "$2" > "$4" ;;
  push) echo "$2" >> "$FAKE_DIR/registry" ;;
  run)
    for arg in "$@"; do
      case "$arg" in *:/scan:ro) dir="${arg%:/scan:ro}" ;; esac
    done
    component="$(sed -n 's|.*/howl2go-\([a-z]*\):.*|\1|p' "$dir/scan.tar")"
    if [[ " $* " == *" --exit-code 3 "* ]]; then
      code="FAKE_CRITICAL_$component"
    else
      echo "report for $component"
      code="FAKE_REPORT_$component"
    fi
    exit "${!code:-0}" ;;
  *) exit 99 ;;
esac
EOF
chmod +x "$tmp/bin/docker"
export PATH="$tmp/bin:$PATH" FAKE_DIR="$tmp"
[ "$(command -v docker)" = "$tmp/bin/docker" ] || { echo "docker is not the fake one, stopping" >&2; exit 1; }

registry=ghcr.io/test
commit=HEAD
sha="$(git -C "$(dirname "$script")" rev-parse HEAD)"
backend="$registry/howl2go-backend:$sha"
frontend="$registry/howl2go-frontend:$sha"

# run <env assignments...>: runs build-images.sh with a clean fake, sets $code, $out and $err
run() {
  rm -f "$tmp/calls" "$tmp/registry" "$tmp/summary"
  touch "$tmp/calls"
  env "$@" GITHUB_STEP_SUMMARY="$tmp/summary" bash "$script" "$registry" "$commit" > "$tmp/out" 2> "$tmp/err"
  code=$?
  out="$(cat "$tmp/out")"
  err="$(cat "$tmp/err")"
}
calls() { grep -c "^$1 " "$tmp/calls"; }
pushed() { if [ -f "$tmp/registry" ]; then tr '\n' ' ' < "$tmp/registry" | sed 's/ $//'; fi; }

run
expect "clean scan: exit 0" 0 "$code"
expect "clean scan: both images pushed" "$backend $frontend" "$(pushed)"
first_push="$(grep -n '^push' "$tmp/calls" | head -1 | cut -d: -f1)"
last_scan="$(grep -n '^run' "$tmp/calls" | tail -1 | cut -d: -f1)"
expect "clean scan: both scanned before the first push" yes "$([ "$last_scan" -lt "$first_push" ] && echo yes)"
expect "clean scan: report in the job summary" 2 "$(grep -c '^### Scan of ghcr.io/test/howl2go-' "$tmp/summary")"
expect "clean scan: report printed" yes "$(grep -q 'report for frontend' <<< "$out" && echo yes)"
trivy_call="$(grep '^run' "$tmp/calls" | head -1)"
expect "trivy pinned" yes "$([[ "$trivy_call" == *"aquasec/trivy:0.76.2@sha256:8f6bb947dbc528902e11f2f5be52f7b519f6a39d5d148f41166f2040499768fb image"* ]] && echo yes)"
expect "trivy only fixable" yes "$([[ "$trivy_call" == *"--ignore-unfixed"* ]] && echo yes)"
expect "trivy gets a read-only copy, not Docker" yes "$([[ "$trivy_call" == *":/scan:ro"* && "$trivy_call" != *docker.sock* ]] && echo yes)"

run FAKE_CRITICAL_backend=3
expect "backend critical: exit 1" 1 "$code"
expect "backend critical: nothing pushed" "" "$(pushed)"
expect "backend critical: frontend not built" 1 "$(calls build)"
expect "backend critical: says why" yes "$(grep -q 'critical vulnerabilities with a fix' <<< "$err" && echo yes)"

run FAKE_CRITICAL_frontend=3
expect "frontend critical: exit 1" 1 "$code"
expect "frontend critical: backend not pushed either" "" "$(pushed)"

run FAKE_CRITICAL_backend=1
expect "scan can't run: exit 1" 1 "$code"
expect "scan can't run: nothing pushed" "" "$(pushed)"
expect "scan can't run: says so" yes "$(grep -q 'could not scan' <<< "$err" && echo yes)"

run FAKE_REPORT_frontend=1
expect "report can't run: exit 1" 1 "$code"
expect "report can't run: nothing pushed" "" "$(pushed)"

run FAKE_SAVE=1
expect "save fails: exit 1" 1 "$code"
expect "save fails: no scan" 0 "$(calls run)"
expect "save fails: nothing pushed" "" "$(pushed)"

run FAKE_IN_REGISTRY="$backend $frontend"
expect "both in the registry: exit 0" 0 "$code"
expect "both in the registry: no build, scan or push" "0 0 0" "$(calls build) $(calls run) $(calls push)"

run FAKE_IN_REGISTRY="$backend"
expect "backend in the registry: exit 0" 0 "$code"
expect "backend in the registry: only frontend built" 1 "$(calls build)"
expect "backend in the registry: only frontend pushed" "$frontend" "$(pushed)"

run FAKE_INSPECT=error
expect "registry check fails: exit 1" 1 "$code"
expect "registry check fails: nothing built" 0 "$(calls build)"

# Reusing a parent's image, in a small repository of its own: release commit r2 changes only the frontend
# since r1, and m merges r2 into a main commit (m0) that changed only the docs.
repo="$tmp/repo"
mkdir -p "$repo/scripts/release" "$repo/app/Howl2Go_backend" "$repo/app/Howl2Go_frontend"
cp "$script" "$(dirname "$script")/helpers.sh" "$repo/scripts/release/"
g() { git -C "$repo" -c core.autocrlf=false -c user.name=test -c user.email=test@example.com "$@"; }
g init -q
echo 1 > "$repo/app/Howl2Go_backend/a"
echo 1 > "$repo/app/Howl2Go_frontend/b"
g add -A && g commit -qm r1
r1="$(g rev-parse HEAD)"
g checkout -qb release
echo 2 > "$repo/app/Howl2Go_frontend/b"
g commit -qam r2
r2="$(g rev-parse HEAD)"
g checkout -q -
echo docs > "$repo/README"
g add README && g commit -qm m0
m0="$(g rev-parse HEAD)"
g merge -q --no-ff -m m release
m="$(g rev-parse HEAD)"
script="$repo/scripts/release/build-images.sh"
img() { echo "$registry/howl2go-$1:$2"; }
release_images="$(img backend "$r2") $(img frontend "$r2")"

commit="$r2"
run FAKE_IN_REGISTRY="$(img backend "$r1") $(img frontend "$r1")"
expect "backend unchanged: exit 0" 0 "$code"
expect "backend unchanged: only frontend built" 1 "$(calls build)"
expect "backend unchanged: parent's image tagged" "buildx imagetools create --tag $(img backend "$r2") $(img backend "$r1")" "$(grep 'imagetools create' "$tmp/calls")"
expect "backend unchanged: both in the registry" "$(img frontend "$r2") $(img backend "$r2")" "$(pushed)"

run FAKE_IN_REGISTRY="$(img backend "$r1") $(img frontend "$r1")" FAKE_CRITICAL_frontend=3
expect "backend unchanged, frontend critical: exit 1" 1 "$code"
expect "backend unchanged, frontend critical: backend not tagged either" "" "$(pushed)"

commit="$m"
run FAKE_IN_REGISTRY="$release_images"
expect "merged release: exit 0" 0 "$code"
expect "merged release: no build or scan" "0 0" "$(calls build) $(calls run)"
expect "merged release: release images tagged" "$(img backend "$m") $(img frontend "$m")" "$(pushed)"

run
expect "merged branch without images: both built" 2 "$(calls build)"

run FAKE_IN_REGISTRY="$release_images" FAKE_INSPECT_ERROR="$(img backend "$m0")"
expect "parent check fails: exit 1" 1 "$code"
expect "parent check fails: nothing built or tagged" "0 " "$(calls build) $(pushed)"

run FAKE_IN_REGISTRY="$release_images" FAKE_CREATE=1
expect "tagging fails: exit 1" 1 "$code"
expect "tagging fails: says so" yes "$(grep -q "could not tag $(img backend "$r2")" <<< "$err" && echo yes)"

# A checkout one commit deep has no parents to compare with, two deep has both of a merge's parents
for depth in 1 2; do
  git clone -q --no-local --depth "$depth" "$repo" "$tmp/depth$depth" 2>/dev/null
  script="$tmp/depth$depth/scripts/release/build-images.sh"
  run FAKE_IN_REGISTRY="$release_images"
  expect "merged release, $depth commit(s) deep: builds" "$(( depth == 1 ? 2 : 0 ))" "$(calls build)"
done

echo "$(basename "$0"): $passed passed, $failed failed"
[ "$failed" -eq 0 ]
