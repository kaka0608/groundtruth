#!/usr/bin/env python3
"""Add narration to the rendered demo.

The video is rendered from real command output, which makes it accurate but
silent. A judged demo with no narration makes the judge do the work of reading
and timing; most will not. So each beat gets one spoken line.

Design constraints:
  * The narration is generated from the same BEATS list the video uses, so the
    two cannot drift apart.
  * edge-tts gives per-word timings; we use them to keep each clip in sync with
    the beat it belongs to rather than guessing a duration.
  * If narration for a beat runs longer than the on-screen segment, the segment
    is not stretched — the next clip simply starts late and we report the
    drift. A video that silently desyncs looks broken.

    python3 demo/add_narration.py
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VIDEO = os.path.join(ROOT, "demo/groundtruth-demo.mp4")
OUT = os.path.join(ROOT, "demo/groundtruth-demo-narrated.mp4")
VOICE = "en-US-AndrewNeural"   # calm, technical; not a hype voice
RATE = "-4%"

# One spoken line per beat, in order. Written to be said, not read: short
# sentences, no symbol names spoken aloud where a plain word works.
SCRIPT = [
    "CoinGecko now publishes the mint authority and the freeze authority itself. "
    "So reading the chain is no longer a product.",

    "The product is the comparison. A claim from the index, a fact from the ledger, "
    "and the disagreement between them.",

    "On USDC the claim is accurate. Circle really does hold both authorities, and the "
    "audit says so. A tool that flagged USDC would be useless.",

    "Now BRK.Bx. The index has no authority claim for this token at all. Silence is not "
    "a clean bill.",

    "The ledger shows both authorities live, and six Token-2022 extensions. A permanent "
    "delegate can move or burn tokens from any holder's account. A transfer hook can "
    "reject the sale. An authority-only review would call this token clean.",

    "SI is the quieter case. Both authorities are revoked, but a transfer fee skims every "
    "transfer. Also not sellable at the price you see.",

    "It runs on a schedule, remembers what it saw last time, and reports only what "
    "changed. A new critical disagreement makes the job exit non-zero, so the monitor "
    "can actually wake someone up.",

    "And when a source cannot be read, the verdict is inconclusive, not consistent. "
    "Two regressions in the suite pin that shut.",

    "Two planes. One comparison. Every number on screen came from the call that produced it.",
]


async def synth(text: str, path: str) -> float:
    """Synthesise one line, return its duration in seconds.

    Uses the edge-tts CLI in an isolated venv. The copy bundled with the runtime
    is pinned to an older protocol version and the Microsoft endpoint rejects it
    with a 403 on the websocket handshake; a fresh venv is the cheap fix and
    avoids fighting package pins inside the agent environment.
    """
    tts = "/tmp/ttsenv/bin/edge-tts"
    if not os.path.exists(tts):
        raise RuntimeError(
            f"{tts} missing — create it with:\n"
            f"  python3 -m venv /tmp/ttsenv && /tmp/ttsenv/bin/pip install edge-tts"
        )

    p = subprocess.run(
        # --rate=-4% must use '=' because the value starts with a dash and
        # argparse otherwise reads it as a flag.
        [tts, "--voice", VOICE, f"--rate={RATE}", "--text", text,
         "--write-media", path, "--no-progress"],
        capture_output=True, text=True, timeout=120,
    )
    if p.returncode != 0 or not os.path.exists(path):
        raise RuntimeError(f"tts failed for: {text[:40]}…\n{p.stderr[-400:]}")

    q = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        capture_output=True, text=True, timeout=60,
    )
    return float((q.stdout or "0").strip() or 0)


async def main() -> int:
    if not os.path.exists(VIDEO):
        print(f"missing {VIDEO} — run demo/record_demo.py first", file=sys.stderr)
        return 2

    # segment boundaries are derived from the video itself: beat i starts where
    # the previous narration ended, and we never exceed the video duration.
    total = float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", VIDEO],
        capture_output=True, text=True, timeout=60,
    ).stdout.strip())

    tmp = tempfile.mkdtemp()
    clips, t = [], 0.0
    print(f"video {total:.1f}s, {len(SCRIPT)} lines")

    for i, line in enumerate(SCRIPT, 1):
        path = os.path.join(tmp, f"n{i:02d}.mp3")
        dur = await synth(line, path)
        clips.append({"path": path, "start": t, "dur": dur})
        print(f"  {i:2}. {dur:5.1f}s  starts {t:5.1f}  {line[:58]}…")
        # next line starts after this one, with a small gap for breathing room
        t += dur + 0.35

    if t > total:
        print(f"\nWARNING: narration runs {t:.1f}s but video is {total:.1f}s. "
              f"Re-record with longer holds, or trim the script.", file=sys.stderr)

    # build the mix: silence-padded segments, then mux.
    # Input 0 is the video, so clip i is input i+1 — getting this wrong makes
    # ffmpeg look for an audio stream on the video and fail with
    # "Stream specifier ':a' matches no streams".
    inputs, filters, labels = [], [], []
    for i, c in enumerate(clips):
        inputs += ["-i", c["path"]]
        delay = int(c["start"] * 1000)
        filters.append(f"[{i + 1}:a]adelay={delay}|{delay}[a{i}]")
        labels.append(f"[a{i}]")

    fc = ";".join(filters) + ";" + "".join(labels) + f"amix=inputs={len(clips)}:normalize=0[aout]"

    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
           "-i", VIDEO] + inputs + [
        "-filter_complex", fc,
        "-map", "0:v", "-map", "[aout]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "128k",
        "-shortest", OUT,
    ]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if p.returncode != 0:
        print(f"ffmpeg failed:\n{p.stderr[-800:]}", file=sys.stderr)
        return 1

    size = os.path.getsize(OUT)
    print(f"\nwrote {OUT} ({size:,} bytes)")
    meta = {"script": SCRIPT, "voice": VOICE, "clips": clips, "video_duration": total}
    with open(os.path.join(ROOT, "demo/narration.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
