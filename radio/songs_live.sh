#!/bin/bash
# WealthWave FM Songs: 24/7 live that loops the karaoke song videos in songs/ (no re-encoding, tiny CPU).
# Stream key lives in /etc/wealthwave-songs.env as STREAM_KEY=xxxx-xxxx-xxxx-xxxx-xxxx
set -e
D=/opt/wealthwave-radio/songs
L=/run/wealthwave-songs/playlist.txt
mkdir -p /run/wealthwave-songs
ls $D/*.mp4 >/dev/null 2>&1 || { echo "No song videos yet"; sleep 600; exit 1; }
# Christmas songs first in December up to Boxing Day, then everything shuffled
M=$(date +%m); DAY=$(date +%d)
: > $L
if [ "$M" = "12" ] && [ "$DAY" -le 26 ] && ls $D/xmas-*.mp4 >/dev/null 2>&1; then
  for f in $(ls $D/xmas-*.mp4 | shuf); do echo "file '$f'" >> $L; done
  for f in $(ls $D/*.mp4 | grep -v '/xmas-' | shuf | head -4); do echo "file '$f'" >> $L; done
else
  for f in $(ls $D/*.mp4 | grep -v '/xmas-' | shuf); do echo "file '$f'" >> $L; done
  [ -s $L ] || for f in $(ls $D/*.mp4 | shuf); do echo "file '$f'" >> $L; done
fi
exec ffmpeg -hide_banner -loglevel warning -re -stream_loop -1 -f concat -safe 0 -i $L -c copy \
  -f flv "rtmp://a.rtmp.youtube.com/live2/${STREAM_KEY}"
