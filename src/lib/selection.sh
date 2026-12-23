#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Shared policy between orchestrator and emergency NM observer.
WAN_MODE_FILE="${WAN_MODE_FILE:-/var/lib/linux-dual-wan-failover/selection-mode}"

read_wan_mode() {
    local mode
    mode=$(cat "$WAN_MODE_FILE" 2>/dev/null || true)
    case "$mode" in
        primary|backup) printf '%s\n' "$mode" ;;
        *) printf 'auto\n' ;;
    esac
}

write_wan_mode() {
    local mode="$1" tmp
    case "$mode" in auto|primary|backup) ;; *) return 1 ;; esac
    tmp=$(mktemp "${WAN_MODE_FILE}.XXXXXX") || return 1
    if printf '%s\n' "$mode" > "$tmp" && chmod 0644 "$tmp" && mv -T "$tmp" "$WAN_MODE_FILE"; then
        return 0
    fi
    rm -f "$tmp"
    return 1
}
