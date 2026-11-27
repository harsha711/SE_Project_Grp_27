#!/usr/bin/env bash
# Starts a release: cuts release/vX.Y.Z from the tip of dev, opens the release issue, and opens a draft PR into main
# listing the PRs merged into dev since main. Creates nothing unless every check passes first.
# Usage: cut-release.sh X.Y.Z   (DRY_RUN=1 prints the issue and the PR instead of creating them)
# Needs GITHUB_REPOSITORY, GITHUB_TOKEN (reads, and opens the issue) and RELEASE_TOKEN (the branch and the PR).
# GitHub starts no workflows for a branch or PR made with a workflow's own GITHUB_TOKEN, so without RELEASE_TOKEN
# the branch wouldn't deploy staging and the PR's required checks would never run.
set -euo pipefail
source "$(dirname "$0")/helpers.sh"

[ "$#" -eq 1 ] && [[ "$1" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "usage: cut-release.sh X.Y.Z, got '$*'"
version="$1"
branch="release/v$version"
[ -n "${GITHUB_REPOSITORY:-}" ] && [ -n "${GITHUB_TOKEN:-}" ] || fail "GITHUB_REPOSITORY and GITHUB_TOKEN must be set"
[ -n "${DRY_RUN:-}" ] || [ -n "${RELEASE_TOKEN:-}" ] || fail "RELEASE_TOKEN must be set (app/docs/RELEASE.md)"
api_url="${GITHUB_API_URL:-https://api.github.com}/repos/$GITHUB_REPOSITORY"

# api <token> <method> <path> [json body]: prints the response and fails on an HTTP error.
# The token goes to curl through a config on stdin, so it never shows up in process arguments.
api() {
  local args=(-fsS --config - -X "$2" -H "Accept: application/vnd.github+json")
  [ "$#" -lt 4 ] || args+=(--data "$4")
  printf 'header = "Authorization: Bearer %s"\n' "$1" | curl "${args[@]}" "$api_url$3"
}
http_status() {
  printf 'header = "Authorization: Bearer %s"\n' "$GITHUB_TOKEN" | curl -sS --config - -o /dev/null -w '%{http_code}' "$api_url$1"
}

for path in "/branches/$branch" "/git/ref/tags/v$version"; do
  status="$(http_status "$path")"
  [ "$status" = 404 ] || fail "v$version is already cut or published, or GitHub couldn't be asked: $path returned HTTP $status"
done

sha="$(api "$GITHUB_TOKEN" GET /branches/dev | jq -r .commit.sha)"
short="${sha:0:7}"
checks="$(api "$GITHUB_TOKEN" GET "/commits/$sha/check-runs?per_page=100")"
for check in backend-test frontend-test semgrep; do
  # The newest run of each check main requires decides
  result="$(jq -r --arg n "$check" '[.check_runs[] | select(.name == $n)] | sort_by(.started_at) | last | .conclusion // "missing"' <<< "$checks")"
  [ "$result" = success ] || fail "$check on dev ($short) is $result, so dev isn't ready to release"
done

# PRs merged into dev whose commits aren't on main yet. GitHub credits a stacked PR's commits to the PR that carried
# them into dev, so a stacked PR shows only through that one; add it to the list by hand.
# The responses go to jq on stdin: as an argument, long PR bodies (Dependabot's release notes) exceed the size limit.
prs="$(for commit in $(api "$GITHUB_TOKEN" GET "/compare/main...$sha" | jq -r '.commits[].sha'); do
  api "$GITHUB_TOKEN" GET "/commits/$commit/pulls" || fail "couldn't list the PRs of commit $commit"
done | jq -cs '[.[][] | select(.base.ref == "dev" and .merged_at != null and .head.ref != "main") | {number, title, body}] | unique_by(.number)')"
[ "$(jq length <<< "$prs")" -gt 0 ] || fail "dev ($short) has no merged PRs that main doesn't have"
included="$(jq -r '.[] | "- #\(.number): \(.title)"' <<< "$prs")"
# The issues the included PRs close. Their own keywords didn't fire because they merged into dev.
closes="$(jq -r '.[].body // ""' <<< "$prs" | grep -oiE '\b(close[sd]?|fix(e[sd])?|resolve[sd]?):? +#[0-9]+' | grep -oE '[0-9]+' | sort -un || true)"

issue_title="release: prepare v$version"
issue_body="Prepare v$version from \`dev\` at \`$short\`, cut by the Cut release workflow.

- [x] Compare \`dev\` with \`main\` and list the included PRs.
- [x] Check that \`backend-test\`, \`frontend-test\` and \`semgrep\` pass on \`$short\`.
- [x] Cut \`$branch\` and open the release PR into \`main\`.
- [ ] Check that the push deployed staging and passed the smoke check.
- [ ] Review the release PR: its \`Closes\` lines, validation and what wasn't verified.
- [ ] Merge the release PR into \`main\` and check that \`production.yml\` released production and published v$version.

Done when the reviewed \`$branch\` PR is merged into \`main\` with its required checks passing, staging and production were deployed by the workflows, and v$version is published."

pr_body() {
  printf '## Release v%s\n\nCut from `dev` at `%s` by the Cut release workflow. Pushing the branch runs the release-branch workflow (gates, image scan, staging deploy and smoke check), and merging it into `main` runs `production.yml`.\n\n' "$version" "$short"
  printf '### Included PRs\n\n%s\n\n' "$included"
  printf '### Validation\n\n- `backend-test`, `frontend-test` and `semgrep` passed on `%s`.\n- Staging: the release-branch run on `%s`.\n\n' "$short" "$branch"
  printf '### Not verified for this release\n\n- To fill in before this PR is marked ready.\n\n'
  printf 'Closes #%s\n' "$1"
  [ -z "$closes" ] || printf 'Closes #%s\n' $closes
  printf '\nThe Closes lines after the first come from the included PRs. Before marking this ready, change each one whose "Done when" isn'"'"'t met to Refs.\n'
}

if [ -n "${DRY_RUN:-}" ]; then
  printf '# Issue: %s\n\n%s\n\n# Draft PR %s into main\n\n' "$issue_title" "$issue_body" "$branch"
  pr_body N
  exit 0
fi

issue="$(api "$GITHUB_TOKEN" POST /issues "$(jq -n --arg t "$issue_title" --arg b "$issue_body" '{title: $t, body: $b}')" | jq -r .number)"
log "opened #$issue"
api "$RELEASE_TOKEN" POST /git/refs "$(jq -n --arg r "refs/heads/$branch" --arg s "$sha" '{ref: $r, sha: $s}')" > /dev/null \
  || fail "couldn't create $branch; close #$issue before trying again"
log "created $branch at $short"
pr="$(api "$RELEASE_TOKEN" POST /pulls "$(jq -n --arg t "Release v$version" --arg h "$branch" --arg b "$(pr_body "$issue")" \
  '{title: $t, head: $h, base: "main", body: $b, draft: true}')" | jq -r .html_url)"
log "opened $pr"
echo "Cut $branch at $short: #$issue, $pr" >> "${GITHUB_STEP_SUMMARY:-/dev/null}"
