#!/usr/bin/env bash
ROUTER_FLOOR="0.26.0"
TIER_LEGACY="0.22.1 0.22.2"
exec "$CYCLE_PYTHON" -B "$(dirname "$0")/tier_route.py" "$ROUTER_FLOOR" "$TIER_LEGACY" "$@"
