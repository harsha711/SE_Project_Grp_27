# shellcheck shell=bash
# Shared setup for the release script tests. Sourced by each *.test.sh, not run directly.
# Each test file works in its own temp folder, with a fake kubectl first on PATH, so no cluster is touched.

# shellcheck disable=SC2034 # used by the test files that source this one
release_dir="$(cd "$(dirname "$0")/.." && pwd)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin"
passed=0
failed=0

# Installs the fake kubectl read from stdin. Stops if kubectl still resolves to anything else.
use_fake_kubectl() {
  cat > "$tmp/bin/kubectl"
  chmod +x "$tmp/bin/kubectl"
  export PATH="$tmp/bin:$PATH"
  [ "$(command -v kubectl)" = "$tmp/bin/kubectl" ] || { echo "kubectl is not the fake one, stopping" >&2; exit 1; }
}

# expect <name> <wanted> <got> [details shown on a failure]
expect() {
  if [ "$2" = "$3" ]; then
    passed=$((passed + 1))
    printf 'ok    %s\n' "$1"
  else
    failed=$((failed + 1))
    printf 'FAIL  %s: wanted %s, got %s %s\n' "$1" "$2" "$3" "${4-}"
  fi
}

# Prints the summary line and exits 1 if anything failed
report() {
  echo "$(basename "$0"): $passed passed, $failed failed"
  [ "$failed" -eq 0 ]
}
