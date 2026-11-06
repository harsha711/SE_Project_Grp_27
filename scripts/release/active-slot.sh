#!/usr/bin/env bash
# Prints the live slot for a component.
# Usage: active-slot.sh <component> <namespace>
set -euo pipefail
source "$(dirname "$0")/helpers.sh"

[ "$#" -eq 2 ] || fail "usage: active-slot.sh <component> <namespace>"
component="$1"
namespace="$2"
require_component "$component"

active_slot "$component" "$namespace"
echo
