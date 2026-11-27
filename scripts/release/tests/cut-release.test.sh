#!/usr/bin/env bash
# Tests cut-release.sh against a fake curl that answers from files in $STATE, so GitHub is never called.
# Checks that it creates nothing unless every check passes, and which token each write uses.
# Usage: scripts/release/tests/cut-release.test.sh
set -uo pipefail
source "$(dirname "$0")/lib.sh"

cat > "$tmp/bin/curl" <<'EOF'
#!/usr/bin/env bash
s="$STATE"
token="$(sed -n 's/^header = "Authorization: Bearer \(.*\)"$/\1/p')"
url="${*: -1}"
method=GET
for ((i = 1; i <= $#; i++)); do [ "${!i}" = -X ] && { j=$((i + 1)); method="${!j}"; }; done
path="${url#*/repos/o/r}"
echo "$method $path $token" >> "$s/calls"
case "$method $path" in
  "GET /branches/release/"*) [ -f "$s/branch-exists" ] && echo 200 || echo 404 ;;
  "GET /git/ref/tags/"*) echo 404 ;;
  "GET /branches/dev") echo '{"commit":{"sha":"abcdef1234567890"}}' ;;
  "GET /commits/abcdef1234567890/check-runs"*) cat "$s/checks" ;;
  "GET /compare/main...abcdef1234567890") echo '{"commits":[{"sha":"c1"},{"sha":"c2"}]}' ;;
  "GET /commits/c1/pulls") [ -f "$s/big-body" ] && { printf '[{"number":10,"title":"feat: a","body":"Closes #3 %0200000d","base":{"ref":"dev"},"head":{"ref":"x"},"merged_at":"t"}]' 0; exit; }
    [ -f "$s/pulls-fail" ] && exit 22
    echo '[{"number":10,"title":"feat: a","body":"Closes #3","base":{"ref":"dev"},"head":{"ref":"x"},"merged_at":"t"}]' ;;
  # c2 is in #10 and #11; a PR into another branch, a PR still open and a PR into main don't count
  "GET /commits/c2/pulls") echo '[{"number":11,"title":"fix: b","body":"fixes #4, Refs #5","base":{"ref":"dev"},"head":{"ref":"y"},"merged_at":"t"},{"number":10,"title":"feat: a","body":"Closes #3","base":{"ref":"dev"},"head":{"ref":"x"},"merged_at":"t"},{"number":14,"title":"stacked","body":"Closes #8","base":{"ref":"x"},"head":{"ref":"w"},"merged_at":"t"},{"number":12,"title":"open","body":"Closes #6","base":{"ref":"dev"},"head":{"ref":"z"},"merged_at":null},{"number":13,"title":"rel","body":"Closes #7","base":{"ref":"main"},"head":{"ref":"release/v0.1.0"},"merged_at":"t"}]' ;;
  "POST /issues") echo '{"number":99}' ;;
  "POST /git/refs") [ -f "$s/ref-fails" ] && exit 22; echo '{}' ;;
  "POST /pulls") echo '{"html_url":"https://example/pull/100"}' ;;
  *) echo "unexpected call: $method $path" >&2; exit 22 ;;
esac
EOF
chmod +x "$tmp/bin/curl"
export PATH="$tmp/bin:$PATH" GITHUB_REPOSITORY=o/r GITHUB_API_URL=https://api.test GITHUB_TOKEN=gh RELEASE_TOKEN=rel
export STATE="$tmp/state"
green='{"check_runs":[{"name":"backend-test","conclusion":"failure","started_at":"1"},{"name":"backend-test","conclusion":"success","started_at":"2"},{"name":"frontend-test","conclusion":"success","started_at":"1"},{"name":"semgrep","conclusion":"success","started_at":"1"}]}'

# run <args...>: a fresh state, then cut-release.sh; sets $out and $code
run() {
  rm -rf "$STATE"; mkdir -p "$STATE"; touch "$STATE/calls"
  printf '%s' "${checks:-$green}" > "$STATE/checks"
  for f in ${make:-}; do touch "$STATE/$f"; done
  out="$(bash "$release_dir/cut-release.sh" "$@" 2>&1)"; code=$?
}
writes() { grep -c '^POST' "$STATE/calls"; }

run v1.2; expect "a bad version is refused" 1 "$code"
expect "a bad version calls nothing" 0 "$(wc -l < "$STATE/calls")"

make=branch-exists run 1.2.0
expect "an existing branch is refused" 1 "$code"
expect "an existing branch creates nothing" 0 "$(writes)"

checks='{"check_runs":[{"name":"backend-test","conclusion":"success","started_at":"1"},{"name":"backend-test","conclusion":"failure","started_at":"2"},{"name":"frontend-test","conclusion":"success","started_at":"1"},{"name":"semgrep","conclusion":"success","started_at":"1"}]}' run 1.2.0
expect "a failing newest check is refused" 1 "$code"
expect "a failing check creates nothing" 0 "$(writes)"

checks='{"check_runs":[{"name":"backend-test","conclusion":"success","started_at":"1"},{"name":"semgrep","conclusion":"success","started_at":"1"}]}' run 1.2.0
expect "a missing check is refused" 1 "$code"

DRY_RUN=1 RELEASE_TOKEN='' run 1.2.0
expect "a dry run passes without RELEASE_TOKEN" 0 "$code"
expect "a dry run creates nothing" 0 "$(writes)"
expect "the included PRs are the ones merged into dev" "- #10: feat: a|- #11: fix: b" "$(grep '^- #' <<< "$out" | paste -sd'|')"
expect "the Closes lines are the release issue and the PRs' closing keywords" "Closes #N|Closes #3|Closes #4" "$(grep '^Closes' <<< "$out" | paste -sd'|')"

make=big-body DRY_RUN=1 run 1.2.0
expect "a 200 KB PR body is read" "0 - #10: feat: a" "$code $(grep -m1 '^- #' <<< "$out")"

make=pulls-fail run 1.2.0
expect "a failed PR lookup is refused" 1 "$code"
expect "a failed PR lookup creates nothing" 0 "$(writes)"

run 1.2.0
expect "a release is cut" 0 "$code"
expect "the issue, branch and PR are made in order, the branch and PR with RELEASE_TOKEN" \
  "POST /issues gh|POST /git/refs rel|POST /pulls rel" "$(grep '^POST' "$STATE/calls" | paste -sd'|')"

RELEASE_TOKEN='' run 1.2.0
expect "without RELEASE_TOKEN nothing is called" "1 0" "$code $(wc -l < "$STATE/calls")"

make=ref-fails run 1.2.0
expect "a failed branch says which issue to close" 1 "$code"
expect "a failed branch opens no PR" "POST /issues gh|POST /git/refs rel" "$(grep '^POST' "$STATE/calls" | paste -sd'|')"
grep -q 'close #99' <<< "$out" || { failed=$((failed + 1)); echo "FAIL  the error names #99: $out"; }

report
