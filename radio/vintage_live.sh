#!/bin/bash
# WealthWave FM Vintage Café Radio: 24/7 live that loops the weekly café loop videos in vintage/ (no re-encoding, tiny CPU).
# Stream key lives in /etc/wealthwave-vintage.env as STREAM_KEY=xxxx-xxxx-xxxx-xxxx-xxxx
D=/opt/wealthwave-radio/vintage
L=/run/wealthwave-vintage/playlist.txt
mkdir -p /run/wealthwave-vintage
ls $D/live_*.mp4 >/dev/null 2>&1 || { echo "No vintage loops yet"; sleep 600; exit 1; }
: > $L
for i in 1 2 3 4 5 6 7 8; do for f in $(ls $D/live_*.mp4 | shuf); do echo "file '$f'" >> $L; done; done
exec ffmpeg -hide_banner -loglevel warning -re -stream_loop -1 -f concat -safe 0 -i $L -c copy \
  -f flv "rtmp://a.rtmp.youtube.com/live2/${STREAM_KEY}"
