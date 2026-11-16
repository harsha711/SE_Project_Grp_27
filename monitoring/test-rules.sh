#!/usr/bin/env bash
# Checks the Prometheus rules in rules/ and runs the unit tests in tests/. Needs Docker.
# Usage: monitoring/test-rules.sh
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
yq_image=mikefarah/yq:4.44.3
prometheus_image=prom/prometheus:v3.16.0

# The alerts repeat the gate's limits from slo-thresholds.conf. Every such limit in alerts.rules.yaml must
# equal the conf's value, and each must be found at least once, so changing only one side fails here.
drift=0
same_limit() { # <conf key> <regex whose last number is the limit>
  local want got found=0
  want="$(tr -d '\r' < "$here/slo-thresholds.conf" | sed -n "s/^$1=//p")"
  while read -r got; do
    found=$((found + 1))
    if ! awk -v a="$got" -v b="$want" 'BEGIN { exit !(a + 0 == b + 0) }'; then
      echo "ERROR: $1 is '$want' in slo-thresholds.conf but $got in rules/alerts.rules.yaml" >&2
      drift=1
    fi
  done < <(tr -d '\r' < "$here/rules/alerts.rules.yaml" | grep -oE "$2" | grep -oE '[0-9.]+$')
  if [ "$found" = 0 ]; then
    echo "ERROR: no $1 limit found in rules/alerts.rules.yaml" >&2
    drift=1
  fi
}
same_limit WINDOW_SECONDS '\* [0-9]+'
same_limit MIN_REQUESTS 'sli:request_rate:rate5m\{[^}]*\} \* [0-9]+ >= [0-9]+'
same_limit MAX_ERROR_RATIO 'sli:error_ratio:rate5m\{[^}]*\} > [0-9.]+'
same_limit BACKEND_CORE_MAX_P95_SECONDS 'sli:latency_p95:rate5m\{[^}]*route_class="core"\} > [0-9.]+'
same_limit BACKEND_AUTH_MAX_P95_SECONDS 'sli:latency_p95:rate5m\{[^}]*route_class="auth"\} > [0-9.]+'
same_limit FRONTEND_MAX_P95_SECONDS 'sli:latency_p95:rate5m\{service=[^}]*\} > [0-9.]+'
[ "$drift" = 0 ] || exit 1

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# promtool reads plain rule groups, so take the spec out of each PrometheusRule.
# -e stops on a file without a spec, which promtool would otherwise pass as 0 rules.
for file in "$here"/rules/*.yaml; do
  target="$work/$(basename "$file")"
  docker run -i --rm "$yq_image" -e '.spec' < "$file" > "$target"
done
cp "$here"/tests/*.test.yaml "$work/"

# The files go in through stdin instead of a mounted folder, so this works the same in Git Bash and on Linux
tar -C "$work" -cf - . | docker run -i --rm --entrypoint sh "$prometheus_image" -c '
  mkdir /tmp/rules && cd /tmp/rules && tar -xf - &&
  promtool check rules $(ls *.yaml | grep -v "[.]test[.]yaml$") && promtool test rules *.test.yaml'
