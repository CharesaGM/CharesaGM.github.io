#!/bin/bash
# WealthWave FM Radio: install or update from charesagm.github.io/radio, then restart the stream.
set -e
D=/opt/wealthwave-radio
B=https://charesagm.github.io/radio
mkdir -p $D
for f in $(curl -fsSL $B/MANIFEST); do
  mkdir -p "$D/$(dirname $f)"
  curl -fsSL -o "$D/$f.new" "$B/$f"
  mv "$D/$f.new" "$D/$f"
done
curl -fsSL -o $D/VERSION $B/VERSION
chmod +x $D/update.sh
cat > /etc/systemd/system/wealthwave-radio-update.service <<'U'
[Unit]
Description=WealthWave FM Radio auto-update
[Service]
Type=oneshot
ExecStart=/opt/wealthwave-radio/update.sh
U
cat > /etc/systemd/system/wealthwave-radio-update.timer <<'U'
[Unit]
Description=Check for WealthWave FM Radio updates every 15 minutes
[Timer]
OnBootSec=5min
OnUnitActiveSec=15min
[Install]
WantedBy=timers.target
U
systemctl daemon-reload
systemctl enable --now wealthwave-radio-update.timer
systemctl restart wealthwave-radio
echo "WealthWave Radio updated to version $(cat $D/VERSION)"
