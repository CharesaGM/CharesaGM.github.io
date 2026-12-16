#!/bin/bash
# Runs every 15 minutes: if a new version is published, install it.
B=https://charesagm.github.io/radio
NEW=$(curl -fsSL $B/VERSION) || exit 0
[ -n "$NEW" ] && [ "$NEW" != "$(cat /opt/wealthwave-radio/VERSION 2>/dev/null)" ] && curl -fsSL $B/install.sh | bash
exit 0
