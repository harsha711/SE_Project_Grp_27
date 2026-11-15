#!/usr/bin/env bash
# Checks the Prometheus rules in rules/ and runs the unit tests in tests/. Needs Docker.
# Usage: monitoring/test-rules.sh
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
yq_image=mikefarah/yq:4.44.3
prometheus_image=prom/prometheus:v3.16.0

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
