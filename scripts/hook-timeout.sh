#!/bin/sh
# Run a pre-commit test command under a 300-second guard, so a hung test fails
# the hook instead of blocking the commit (DevSecNinja/.github ADR 0016). A
# command that ignores SIGTERM is killed 10 seconds later.
# GNU timeout ships with Linux and Git for Windows. The --version probe skips
# Windows' own timeout.exe, which takes other arguments, when it comes first on
# PATH. Without GNU timeout (stock macOS) the command runs unguarded.
for guard in timeout /usr/bin/timeout gtimeout; do
    if "${guard}" --version >/dev/null 2>&1; then
        exec "${guard}" --kill-after=10 300 "$@"
    fi
done
exec "$@"
