#!/usr/bin/env bats

setup() {
    export WAN_MODE_FILE="$BATS_TEST_TMPDIR/selection-mode"
    source "$BATS_TEST_DIRNAME/../../src/lib/selection.sh"
}

@test "selection defaults to auto and survives separate processes" {
    [ "$(read_wan_mode)" = auto ]
    write_wan_mode backup
    run bash -c 'source "$1"; read_wan_mode' _ "$BATS_TEST_DIRNAME/../../src/lib/selection.sh"
    [ "$output" = backup ]
    write_wan_mode primary
    [ "$(read_wan_mode)" = primary ]
    write_wan_mode auto
    [ "$(read_wan_mode)" = auto ]
}

@test "selection rejects arbitrary mode without replacing previous choice" {
    write_wan_mode backup
    run write_wan_mode bad
    [ "$status" -ne 0 ]
    [ "$(read_wan_mode)" = backup ]
}
