#!/usr/bin/env bash
set -eu
root="$(cd "$(dirname "$0")/../../.." && pwd)"
exec bash "$root/scripts/build/android-test-apk.sh" lesson "$@"
