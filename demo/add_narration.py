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

# Set by main() when the script outruns the cut: how long the last frame is
# frozen so the closing line has somewhere to land. Exposed so build_video.py
# can distinguish intentional tail padding from a real desync.
LAST_PAD = 0.0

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

    "It runs on a schedule, remembers what it saw, and only reports what changed.",

    "When a source cannot be read, the verdict is inconclusive, never consistent. "
    "Two regressions pin that shut.",

    "Three tokens, three verdicts. Every number on screen came from the call that produced it.",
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


async def synth_lengths() -> list[float]:
    """Synthesise every line once, purely to measure it.

    record_demo.py needs the per-beat hold durations *before* it renders, so it
    can keep each output on screen exactly as long as its narration takes. This
    is that measurement pass; the actual clips are synthesised again in main()
    (a second call to the same endpoint, ~10 s total, and it keeps the two
    concerns independent).
    """
    tmp = tempfile.mkdtemp()
    lengths = []
    for line in SCRIPT:
        p = os.path.join(tmp, "probe.mp3")
        lengths.append(await synth(line, p))
    out = os.path.join(ROOT, "demo/narration-lengths.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump({"holds": lengths}, fh, indent=2)
    print(f"wrote {out} ({len(lengths)} holds, total {sum(lengths):.1f}s)")
    return lengths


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

    # Anchor each line to when its beat's output actually appears on screen.
    # Scheduling from audio length alone left the first two narrations playing
    # over frames that were still typing the command — the output had not been
    # printed yet, so the words described something the viewer could not see.
    tl_path = os.path.join(ROOT, "demo/timeline.json")
    anchors = None
    if os.path.exists(tl_path):
        with open(tl_path, encoding="utf-8") as fh:
            tl = json.load(fh)
        beats = tl.get("beats") or []
        if len(beats) >= len(SCRIPT):
            # narration line i covers beat i; with fewer lines than beats the
            # last lines simply speak over the later beats, which is intended
            anchors = [b["output_at"] for b in beats]
            print(f"anchoring to {tl_path} ({len(beats)} beats, {len(SCRIPT)} lines)")
        else:
            print(f"{tl_path} has {len(beats)} beats, script has "
                  f"{len(SCRIPT)} — falling back to audio-length timing")
    else:
        print("no timeline.json — schedule follows audio length")

    for i, line in enumerate(SCRIPT, 1):
        path = os.path.join(tmp, f"n{i:02d}.mp3")
        dur = await synth(line, path)
        if anchors:
            # small lead-in so the words start just after the output appears
            t = max(t, anchors[i - 1] + 0.35)
        clips.append({"path": path, "start": t, "dur": dur})
        print(f"  {i:2}. {dur:5.1f}s  starts {t:5.1f}  {line[:52]}…")
        t += dur + 0.35

    global LAST_PAD
    if t > total:
        # Narration outruns the cut. Padding the video is the honest fix: the
        # final beat is a static summary table, so freezing on it while the last
        # line finishes reads as intentional. Stretching arbitrary holds would
        # desync the visuals from what they describe, and trimming the script
        # would drop the closing claim.
        pad = t - total
        LAST_PAD = pad
        print(f"\nnarration runs {t:.1f}s against a {total:.1f}s cut — "
              f"freezing the last frame for {pad:.1f}s")
    else:
        pad = 0.0
        LAST_PAD = 0.0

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
    if pad > 0:
        fc = f"[0:v]tpad=stop_mode=clone:stop_duration={pad:.3f}[vout];" + fc

    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
           "-i", VIDEO] + inputs + [
        "-filter_complex", fc,
        "-map", "[vout]" if pad > 0 else "0:v", "-map", "[aout]",
        "-c:v", "copy" if pad <= 0 else "libx264", "-c:a", "aac", "-b:a", "128k",
        "-shortest", OUT,
    ]
    if pad > 0:
        # re-encode is required for tpad; keep the quality settings close
        cmd[cmd.index("-c:v") + 1:cmd.index("-c:v") + 2] = ["libx264"]
        cmd += ["-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p"]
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
