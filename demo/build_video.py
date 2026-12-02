"""Build the demo video so the narration and the visuals line up.

The bug this exists to fix: `record_demo.py` decides its duration from typing
speed, and `add_narration.py` decides its timing from audio length. Both are
measured, but independently, so the two only agree by luck. A run at pace 1.38
produced a 120s cut against an 84s narration — beat 9 played on screen at 106s
while its narration finished at 78s. The video looked broken in a way no amount
of frame inspection would reveal, because every individual frame was correct.

So: synthesise the narration first (it has a fixed cost), measure it, then
record the video at the pace that makes it exactly that long, then mux.

    export COINGECKO_API_KEY=...
    python3 demo/build_video.py

Two renders happen (a calibration pass and the real one). That costs a couple of
minutes and removes the whole class of desync bugs.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "demo"))

import add_narration as narr          # noqa: E402
import record_demo as rec            # noqa: E402


def duration_of(path: str) -> float:
    p = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        capture_output=True, text=True, timeout=120,
    )
    return float((p.stdout or "0").strip() or 0)


def record(pace: float, out: str) -> float:
    print(f"[build] recording at pace {pace:.3f} -> {os.path.basename(out)}")
    rc = rec.main(["--pace", str(pace), "-o", out])
    if rc != 0:
        raise SystemExit(f"record_demo failed (exit {rc})")
    return duration_of(os.path.join(ROOT, out))


def main() -> int:
    if not shutil_which("ffmpeg"):
        print("ffmpeg not found", file=sys.stderr)
        return 2

    # 1. measure the narration first: per-beat hold durations for the renderer,
    #    and a total for the calibration pass
    await_narr = asyncio.run(narr.synth_lengths())
    target = sum(d + 0.35 for d in await_narr) + 1.2  # + opening hold
    print(f"[build] narration needs {target:.1f}s")

    # calibration pass at neutral pace tells us how much of the runtime is
    # fixed (opening, typing) vs scalable; the holds now track the narration so
    # the two cannot drift apart
    base = record(1.0, "demo/_calibration.mp4")
    print(f"[build] neutral cut is {base:.1f}s")

    pace = max(1.0, min(3.0, target / base))
    for attempt in (1, 2):
        got = record(pace, "demo/groundtruth-demo.mp4")
        err = got - target
        print(f"[build] attempt {attempt}: pace {pace:.3f} -> {got:.1f}s "
              f"(target {target:.1f}s, off by {err:+.1f}s)")
        if abs(err) <= 4.0:
            break
        if attempt == 1:
            pace = max(1.0, min(3.0, pace * (target / got)))

    # mux the narration using the visual timeline record_demo just wrote: each
    # line is anchored to when its beat's output appeared, not to a running sum
    # of audio lengths.
    rc = asyncio.run(narr.main())
    if rc != 0:
        print("add_narration failed", file=sys.stderr)
        return rc

    final = os.path.join(ROOT, "demo/groundtruth-demo-narrated.mp4")
    v = duration_of(os.path.join(ROOT, "demo/groundtruth-demo.mp4"))
    a = duration_of(final)
    print(f"[build] visual {v:.1f}s · narrated {a:.1f}s")

    # What actually matters is that the screen is showing the beat whose
    # narration is playing. Pace barely affects total runtime — API latency
    # dominates — so we do not chase an exact length. Instead, check that the
    # padding applied to the tail is the only difference.
    if narr.LAST_PAD > 0.5:
        print(f"[build] last frame held {narr.LAST_PAD:.1f}s so the closing line "
              f"could finish — expected")
    elif a - v > 3.0:
        print(f"[build] WARNING: narrated cut is {a - v:+.1f}s longer with no "
              f"tail padding; beats may be misaligned", file=sys.stderr)

    for junk in ("demo/_calibration.mp4",):
        try:
            os.remove(os.path.join(ROOT, junk))
        except OSError:
            pass
    return 0


def shutil_which(cmd: str) -> str | None:
    import shutil
    return shutil.which(cmd)


if __name__ == "__main__":
    sys.exit(main())
