#!/usr/bin/env python3
"""
WealthWave FM Radio v2 - a 24/7 beats + nature live stream to YouTube.

  - Sound, made live so it never repeats: tones that glide from block to block through the day, a soft drone,
    gentle pink/brown noise and real nature recordings (rain, birds, a stream) looped seamlessly.
    NeuroFusion is true binaural (headphones). Every other block uses speaker-friendly beats
    (both tones in both ears, so the beat is heard on any speaker).
  - Picture: a real forest photo for each block (crossfades when the block changes) with live text.

Schedule (UK time) in BLOCKS. Sleep (11pm-6am) follows ~90-minute sleep cycles.
Run by systemd. Settings in /etc/wealthwave-radio.env:  STREAM_KEY=xxxx-xxxx-xxxx-xxxx-xxxx
Test without streaming:  OUT=/tmp/test.mp4 SECONDS=30 python3 radio.py   (FAKE_TIME=19:05 to test a block)
"""
import math
import os
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
from scipy.signal import lfilter

HERE = os.path.dirname(os.path.abspath(__file__))
TZ = ZoneInfo("Europe/London")
SR = 48000
CHUNK = SR // 10                     # 0.1 s of audio per write
W, H, VFPS = 1280, 720, 2            # picture size; frames per second sent to ffmpeg (it repeats them to 24)
TEXT = os.environ.get("TEXT_DIR", "/run/wealthwave-radio")
FONT_SERIF = os.path.join(HERE, "fonts", "serif_italic.ttf")
FONT_SANS = os.path.join(HERE, "fonts", "sans.ttf")

# start hour, title, carrier Hz, beat Hz, noise colour, noise level, code, code meaning,
# background, binaural (headphones), nature sounds {name: level}
BLOCKS = [
    (6, "Morning: Wake & Align", 417.0, 10.0, "pink", 0.022, "520 741 8", "unexpected money",
     "morning", False, {"birds": 0.55}),
    (9, "Deep Focus", 432.0, 14.0, "pink", 0.028, "318 798", "abundance",
     "focus", False, {"rain": 0.22}),
    (13, "Flow State on 528 Hz", 528.0, 10.0, "pink", 0.022, "318 798", "abundance",
     "flow", False, {"stream": 0.45}),
    (18, "NeuroFusion: The Bridge", 639.0, 6.0, "pink", 0.03, "888 412 1289018", "love",
     "neuro", True, {"rain": 0.18}),
    (21, "Wind Down & Manifest", 396.0, 4.5, "brown", 0.04, "888 412 1289018", "love",
     "winddown", False, {"rain": 0.45}),
    (23, "Dream Sleep Cycle", 174.0, 2.5, "brown", 0.05, "520 741 8", "unexpected money",
     "sleep", False, {"rain": 0.5}),
]
WAVE_FOR = lambda b: "Delta" if b < 4 else "Theta" if b < 8 else "Alpha" if b < 13 else "Beta"


SESSION = os.environ.get("SESSION") == "1"     # making a fixed-length video of one block, not the live
SIM = {"t": 0.0}                                # seconds of audio made so far (session mode clock)


def now_london():
    fake = os.environ.get("FAKE_TIME")
    n = datetime.now(TZ)
    if fake:
        h, m = map(int, fake.split(":"))
        n = n.replace(hour=h, minute=m, second=0, microsecond=0)
        if SESSION:
            n += timedelta(seconds=SIM["t"])
    return n


def block_at(now):
    h = now.hour + now.minute / 60
    cur = BLOCKS[-1]
    for b in BLOCKS:
        if h >= b[0]:
            cur = b
    i = BLOCKS.index(cur)
    nxt = BLOCKS[(i + 1) % len(BLOCKS)]
    start = now.replace(hour=cur[0], minute=0, second=0, microsecond=0)
    if start > now:
        start -= timedelta(days=1)
    return cur, nxt, start


def sleep_beat(minutes_in):
    """~90-minute cycles: settle through theta into deep delta, rise into a dreaming theta, settle again."""
    m = minutes_in % 90
    cycle = int(minutes_in // 90) + 1
    if m < 15:
        beat, stage = 5.0 - (m / 15) * 3.0, "Drifting off"
    elif m < 55:
        beat, stage = 2.0, "Deep sleep"
    elif m < 65:
        beat, stage = 2.0 + (m - 55) / 10 * 3.0, "Rising"
    elif m < 80:
        beat, stage = 5.0, "Dreaming"
    else:
        beat, stage = 5.0 - (m - 80) / 10 * 3.0, "Settling"
    return beat, f"Sleep cycle {min(cycle, 5)}  |  {stage}"


def targets(now):
    b, nxt, start = block_at(now)
    carrier, beat, stage = b[2], b[3], ""
    if b[1].startswith("Dream"):
        beat, stage = sleep_beat((now - start).total_seconds() / 60)
    return b, nxt, carrier, beat, stage


def write(name, text):
    p = os.path.join(TEXT, name)
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        f.write(text)
    os.replace(tmp, p)


def decode(path, args):
    return subprocess.run(["ffmpeg", "-loglevel", "error", "-i", path] + args + ["-"],
                          stdout=subprocess.PIPE, check=True).stdout


def load_sounds():
    out = {}
    d = os.path.join(HERE, "sounds")
    for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
        name = f.rsplit(".", 1)[0]
        try:
            raw = decode(os.path.join(d, f), ["-f", "s16le", "-ar", str(SR), "-ac", "2"])
            out[name] = np.frombuffer(raw, dtype="<i2").reshape(-1, 2)
        except Exception as e:
            print("sound failed", f, e, flush=True)
    return out


def load_backgrounds():
    out = {}
    for b in BLOCKS:
        p = os.path.join(HERE, "bg", b[8] + ".jpg")
        raw = decode(p, ["-vf", f"scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "rgb24"])
        out[b[8]] = np.frombuffer(raw, dtype=np.uint8).reshape(H, W, 3)
    return out


class Synth:
    def __init__(self, b, carrier, beat, sounds):
        self.c, self.b = carrier, beat
        self.level = b[5]
        self.noise_mix = 1.0 if b[4] == "brown" else 0.0
        self.bin = 1.0 if b[9] else 0.0
        self.sounds = sounds
        self.slev = {k: b[10].get(k, 0.0) for k in sounds}
        self.spos = {k: 0 for k in sounds}
        self.pl = self.pr = self.pd1 = self.pd2 = self.lfo = 0.0
        self.zp = [np.zeros(3), np.zeros(3)]
        self.zb = [np.zeros(1), np.zeros(1)]
        self.rng = np.random.default_rng()
        self.fade = 0.0

    PINK_B = [0.049922035, -0.095993537, 0.050612699, -0.004408786]
    PINK_A = [1, -2.494956002, 2.017265875, -0.522189400]

    def _noise(self, ch, n):
        w = self.rng.standard_normal(n)
        pink, self.zp[ch] = lfilter(self.PINK_B, self.PINK_A, w, zi=self.zp[ch])
        brown, self.zb[ch] = lfilter([0.02], [1, -0.995], w, zi=self.zb[ch])
        return pink * 3.0, brown * 1.6

    def _nature(self, n):
        mix = np.zeros((n, 2))
        for k, buf in self.sounds.items():
            if self.slev[k] < 0.002:
                continue
            p = self.spos[k]
            idx = (p + np.arange(n)) % len(buf)
            mix += buf[idx].astype(np.float64) / 32768.0 * self.slev[k]
            self.spos[k] = (p + n) % len(buf)
        return mix

    def chunk(self, b, carrier, beat):
        n = CHUNK
        k = 1 - math.exp(-0.1 / 25.0)                  # glide to the new block over ~1 minute
        c0, b0, l0, bin0 = self.c, self.b, self.level, self.bin
        self.c += (carrier - self.c) * k
        self.b += (beat - self.b) * k
        self.level += (b[5] - self.level) * k
        self.noise_mix += ((1.0 if b[4] == "brown" else 0.0) - self.noise_mix) * k
        self.bin += ((1.0 if b[9] else 0.0) - self.bin) * k
        for s in self.slev:
            self.slev[s] += (b[10].get(s, 0.0) - self.slev[s]) * k
        c = np.linspace(c0, self.c, n, endpoint=False)
        bt = np.linspace(b0, self.b, n, endpoint=False)
        lvl = np.linspace(l0, self.level, n, endpoint=False)
        bn = np.linspace(bin0, self.bin, n, endpoint=False)
        dt = 2 * np.pi / SR
        phl = self.pl + np.cumsum(c * dt)
        phr = self.pr + np.cumsum((c + bt) * dt)
        phd1 = self.pd1 + np.cumsum(c * 0.5 * dt)
        phd2 = self.pd2 + np.cumsum(c * 0.75 * dt)
        lfo = self.lfo + np.arange(1, n + 1) * (2 * np.pi * 0.03 / SR)
        self.pl, self.pr, self.pd1, self.pd2, self.lfo = phl[-1] % (2 * np.pi), phr[-1] % (2 * np.pi), \
            phd1[-1] % (2 * np.pi), phd2[-1] % (2 * np.pi), lfo[-1] % (2 * np.pi)
        swell = 0.75 + 0.25 * np.sin(lfo)
        drone = (0.5 * np.sin(phd1) + 0.25 * np.sin(phd2)) * swell
        sl, sr = np.sin(phl), np.sin(phr)
        both = 0.5 * (sl + sr)                          # speaker-friendly: the beat is in the air, not the head
        nat = self._nature(n)
        out = []
        for ch, tone in ((0, sl), (1, sr)):
            pink, brown = self._noise(ch, n)
            noise_sig = (1 - self.noise_mix) * pink + self.noise_mix * brown
            t = bn * tone + (1 - bn) * both
            out.append(0.2 * t + 0.06 * drone + lvl * noise_sig + nat[:, ch])
        st = np.stack(out, axis=1)
        if self.fade < 1:
            f = np.clip(self.fade + np.arange(n) / (SR * 5), 0, 1)[:, None]
            st *= f
            self.fade = float(f[-1, 0])
        st = np.tanh(st * 1.3) / 1.3                     # soft limiter
        return (st * 32767 * 0.9).astype("<i2").tobytes()


class Picture(threading.Thread):
    """Sends the background to ffmpeg VFPS times a second; crossfades over ~8 s when the block changes."""
    def __init__(self, fifo, bgs, first):
        super().__init__(daemon=True)
        self.fifo, self.bgs, self.want, self.cur = fifo, bgs, first, first
        self.alpha = 1.0

    def run(self):
        try:
            with open(self.fifo, "wb", buffering=0) as f:
                shown = self.bgs[self.cur]
                prev = shown
                while True:
                    if self.want != self.cur:
                        prev, self.cur, self.alpha = shown, self.want, 0.0
                    if self.alpha < 1.0:
                        self.alpha = min(1.0, self.alpha + 1.0 / (8 * VFPS))
                        a = self.alpha * self.alpha * (3 - 2 * self.alpha)
                        shown = (prev.astype(np.uint16) * int(256 * (1 - a)) +
                                 self.bgs[self.cur].astype(np.uint16) * int(256 * a) >> 8).astype(np.uint8)
                    else:
                        shown = self.bgs[self.cur]
                    f.write(shown.tobytes())
        except (BrokenPipeError, OSError):
            pass


def update_text(now, b, nxt, carrier, beat, stage):
    write("title.txt", b[1])
    wave = WAVE_FOR(beat)
    nature = " and ".join({"rain": "soft rain", "birds": "birdsong"}.get(k, k) for k, v in b[10].items() if v > 0)
    if stage:
        line = f"{stage}  |  {wave} {beat:.1f} Hz on {carrier:.0f} Hz"
    else:
        line = f"{wave} {round(beat * 2) / 2:g} Hz on {carrier:.0f} Hz"
    line += "  |  binaural" if b[9] else "  |  speakers are fine"
    if nature:
        line += f"  |  {nature}"
    write("stage.txt", line)
    write("ears.txt", f"HEADPHONES ON for this block   |   Left ear {carrier:.0f} Hz   |   Right ear {carrier + beat:.0f} Hz"
          if b[9] else " ")
    when = "TONIGHT'S CODE" if now.hour >= 18 or now.hour < 6 else "TODAY'S CODE"
    write("code.txt", f"{when}   {b[6]}   |   {b[7]}")
    if SESSION:
        write("next.txt", os.environ.get("SESSION_FOOTER", "Loop it as long as you like"))
        write("clock.txt", " ")
        write("code.txt", f"THE CODE   {b[6]}   |   {b[7]}")
    else:
        write("next.txt", f"Next: {nxt[1]} at {nxt[0]}:00")
        write("clock.txt", now.strftime("%H:%M"))


SH = "shadowcolor=black@0.8:shadowx=2:shadowy=2"
FILTER = (
    "[0:v]fps=24,format=yuv420p,"
    "drawtext=fontfile={sans}:text='{header}':fontcolor=0xE6C88A:fontsize=22:x=60:y=50:" + SH + ","
    "drawtext=fontfile={sans}:textfile={t}/clock.txt:reload=1:fontcolor=0xF3EBDD@0.85:fontsize=24:x=w-tw-60:y=48:" + SH + ","
    "drawtext=fontfile={serif}:textfile={t}/title.txt:reload=1:fontcolor=0xF7F0E3:fontsize=76:x=(w-tw)/2:y=230:shadowcolor=black@0.55:shadowx=2:shadowy=2,"
    "drawtext=fontfile={sans}:textfile={t}/stage.txt:reload=1:fontcolor=0xE6C88A:fontsize=26:x=(w-tw)/2:y=335:" + SH + ","
    "drawtext=fontfile={sans}:textfile={t}/ears.txt:reload=1:fontcolor=0xF3EBDD:fontsize=24:x=(w-tw)/2:y=395:" + SH + ","
    "drawtext=fontfile={sans}:textfile={t}/code.txt:reload=1:fontcolor=0xE6C88A:fontsize=30:x=(w-tw)/2:y=470:" + SH + ","
    "drawtext=fontfile={sans}:textfile={t}/next.txt:reload=1:fontcolor=0xF3EBDD@0.85:fontsize=22:x=(w-tw)/2:y=640:" + SH + "[v]"
)


def ffmpeg_cmd(fifo):
    out = os.environ.get("OUT")
    key = os.environ.get("STREAM_KEY", "").strip()
    dest = (["-t", os.environ.get("SECONDS", "30"), out] if out else
            ["-f", "flv", f"rtmp://a.rtmp.youtube.com/live2/{key}"])
    pace = [] if SESSION else ["-re"]
    enc = (["-preset", "medium", "-crf", "26"] if SESSION else ["-preset", "superfast", "-b:v", "2500k"])
    return ["ffmpeg", "-hide_banner", "-loglevel", "warning", "-y"] + pace + [
            "-thread_queue_size", "64", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
            "-framerate", str(VFPS), "-i", fifo,
            "-thread_queue_size", "1024", "-f", "s16le", "-ar", str(SR), "-ac", "2", "-i", "pipe:0",
            "-filter_complex", FILTER.format(sans=FONT_SANS, serif=FONT_SERIF, t=TEXT,
                                             header=os.environ.get("HEADER", "WEALTHWAVE FM RADIO   |   LIVE 24/7")),
            "-map", "[v]", "-map", "1:a",
            "-c:v", "libx264"] + enc + ["-tune", "stillimage", "-r", "24", "-g", "240" if SESSION else "48",
            "-maxrate", "2500k", "-bufsize", "5000k",
            "-c:a", "aac", "-b:a", "192k" if SESSION else "256k", "-ar", str(SR), "-ac", "2"] + (["-movflags", "+faststart"] if SESSION else []) + dest


def main():
    if not os.environ.get("OUT") and not os.environ.get("STREAM_KEY"):
        sys.exit("No STREAM_KEY set in /etc/wealthwave-radio.env")
    os.makedirs(TEXT, exist_ok=True)
    fifo = os.path.join(TEXT, "picture.fifo")
    if os.path.exists(fifo):
        os.remove(fifo)
    os.mkfifo(fifo)
    sounds, bgs = load_sounds(), load_backgrounds()
    now = now_london()
    b, nxt, carrier, beat, stage = targets(now)
    update_text(now, b, nxt, carrier, beat, stage)
    synth = Synth(b, carrier, beat, sounds)
    proc = subprocess.Popen(ffmpeg_cmd(fifo), stdin=subprocess.PIPE)
    pic = Picture(fifo, bgs, b[8])
    pic.start()
    signal.signal(signal.SIGTERM, lambda *_: (proc.terminate(), sys.exit(0)))
    last_text = 0
    total = float(os.environ.get("SECONDS", "0"))
    end = time.time() + total + 2 if os.environ.get("OUT") and not SESSION else None
    clock = (lambda: SIM["t"]) if SESSION else time.time
    first = b                                   # a session video stays on its block
    try:
        while proc.poll() is None:
            now = now_london()
            b, nxt, carrier, beat, stage = targets(now)
            if SESSION and b is not first:
                b, carrier, beat = first, first[2], (beat if first[1].startswith("Dream") else first[3])
            pic.want = b[8]
            pcm = synth.chunk(b, carrier, beat)
            SIM["t"] += CHUNK / SR
            if SESSION and SIM["t"] > total - 8:          # gentle fade at the very end, so it loops softly
                a = np.frombuffer(pcm, dtype="<i2").astype(np.float32) * max(0.0, (total - SIM["t"]) / 8)
                pcm = a.astype("<i2").tobytes()
            proc.stdin.write(pcm)
            if clock() - last_text > 5:
                update_text(now, b, nxt, synth.c, synth.b, stage)
                last_text = clock()
            if (end and time.time() > end) or (SESSION and SIM["t"] > total + 2):
                break
    except BrokenPipeError:
        pass
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        proc.wait()
    sys.exit(proc.returncode or 0)


if __name__ == "__main__":
    main()
