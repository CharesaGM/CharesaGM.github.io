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
chmod +x $D/songs_live.sh 2>/dev/null || true
cat > /etc/systemd/system/wealthwave-songs.service <<'U'
[Unit]
Description=WealthWave FM Songs (24/7 YouTube live of the karaoke song videos)
After=network-online.target
Wants=network-online.target
ConditionPathExists=/etc/wealthwave-songs.env
[Service]
EnvironmentFile=/etc/wealthwave-songs.env
ExecStart=/opt/wealthwave-radio/songs_live.sh
Restart=always
RestartSec=10
[Install]
WantedBy=multi-user.target
U
chmod +x $D/vintage_live.sh 2>/dev/null || true
cat > /etc/systemd/system/wealthwave-vintage.service <<'U'
[Unit]
Description=WealthWave FM Vintage Cafe Radio (24/7 YouTube live of the weekly cafe loop videos)
After=network-online.target
Wants=network-online.target
ConditionPathExists=/etc/wealthwave-vintage.env
[Service]
EnvironmentFile=/etc/wealthwave-vintage.env
ExecStart=/opt/wealthwave-radio/vintage_live.sh
Restart=always
RestartSec=10
[Install]
WantedBy=multi-user.target
U
systemctl daemon-reload
systemctl enable --now wealthwave-radio-update.timer
systemctl enable wealthwave-songs >/dev/null 2>&1
systemctl enable wealthwave-vintage >/dev/null 2>&1
systemctl restart wealthwave-radio
[ -f /etc/wealthwave-songs.env ] && systemctl restart wealthwave-songs
[ -f /etc/wealthwave-vintage.env ] && systemctl restart wealthwave-vintage
echo "WealthWave Radio updated to version $(cat $D/VERSION)"
