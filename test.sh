#!/bin/sh
# Every suite at once, then the Swift helpers' own tests. Ends with 1 when one of them fails.
set -eu
CDPATH= cd -- "$(dirname -- "$0")"

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
trap 'exit 1' HUP INT TERM
names=

start() { # name, command...
    name=$1
    shift
    names="$names $name"
    (
        code=0
        "$@" >"$tmp/$name.log" 2>&1 || code=$?
        echo "$code" >"$tmp/$name.code"
    ) &
}

report() { # one line for each suite, and all of the output of one that failed
    wait
    for name in $names; do
        if [ "$(cat "$tmp/$name.code" 2>/dev/null)" = 0 ]; then
            printf '%-14s %s\n' "$name" "$(grep -E '^(Ran |OK|ALL PASS|. (tests|pass) )' "$tmp/$name.log" | tr '\n' ' ')"
        else
            printf '%-14s FAILED\n' "$name"
            cat "$tmp/$name.log"
            failed=true
        fi
    done
    names=
}

swift_test() { # name, sources...: build it, then let it test itself in an empty home folder
    program=$tmp/$1-program
    shift
    swiftc "$@" -o "$program"
    HOME=$tmp "$program" --self-test
}

failed=false
for suite in alfred sidebars shared closing-lines child-chats recovery peek; do
    start "$suite" /usr/bin/python3 -m unittest discover -s "$suite/tests"
done
start install /usr/bin/python3 -m unittest discover -s tests
if command -v node >/dev/null; then
    start sidebar-lists node --test sidebars/tests/states.test.js sidebars/tests/ops.test.js
else
    echo "node is missing, skipping the sidebar state tests."
fi
report

if command -v swiftc >/dev/null; then
    start peek-app swift_test peek peek/*.swift shared/Permission.swift
    start jump-app swift_test jump jump/main.swift shared/Permission.swift
    report
else
    echo "swiftc is missing, skipping the self-tests of peek and jump."
fi

if "$failed"; then
    echo "FAILED"
    exit 1
fi
echo "All tests passed."
