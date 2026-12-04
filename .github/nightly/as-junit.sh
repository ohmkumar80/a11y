#!/usr/bin/env bash
# Runs a command and records its outcome as a one-test JUnit file, so a failing gate (for example the design-token
# contrast check) reaches the bug reporter the same way a failing test does.
# Usage: as-junit.sh <out.xml> <suite-label> <classname> <test-name> -- <command...>
set -u
out=$1; label=$2; cls=$3; name=$4; shift 5
log=$(mktemp)
"$@" >"$log" 2>&1; code=$?
cat "$log"
esc() { sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g' -e 's/"/\&quot;/g' | tr -d '\000-\010\013\014\016-\037'; }
mkdir -p "$(dirname "$out")"
if [ "$code" -eq 0 ]; then
  printf '<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="%s" tests="1" failures="0"><testcase classname="%s" name="%s"/></testsuite></testsuites>\n' "$label" "$cls" "$name" >"$out"
else
  msg=$(tail -n 30 "$log" | esc)
  printf '<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="%s" tests="1" failures="1"><testcase classname="%s" name="%s"><failure message="exit code %s">%s</failure></testcase></testsuite></testsuites>\n' "$label" "$cls" "$name" "$code" "$msg" >"$out"
fi
rm -f "$log"
exit "$code"
