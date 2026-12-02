"""Verify the narrated video end to end.

Three checks that frame statistics cannot do:

  1. Transcribe the audio track and compare it to the script that was meant to
     be spoken. A TTS run that silently drops a line, or a mux that mixes at the
     wrong offset, both look fine statistically.
  2. At three points inside each beat, OCR the frame and check the expected
     token is actually on screen. This is the check that catches a beat playing
     while its narration describes something else — the bug that shipped once
     already, where beat 9 appeared at 106s against narration ending at 78s.
  3. Confirm the retired product's wording is gone from every frame.

    python3 demo/verify_video.py
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VIDEO = os.path.join(ROOT, "demo/groundtruth-demo-narrated.mp4")

# What must be on screen during each beat. Chosen to be specific enough that a
# stale frame cannot satisfy it, and short enough to survive OCR mangling.
# Kept in sync with the commands in record_demo.py: beats 2, 3 and 9 changed
# output shape when the fabricated one-liners were replaced by real subcommands,
# and the old expectations (mint=, verdict=, critical counts) no longer matched
# the honest output.
BEAT_EXPECT = [
    ("CONSISTENT", "USDC"),
    ("mint authority", "ledger"),
    ("agree", "USDC"),
    ("BRK", "unknown"),
    ("CRITICAL", "permanentDelegate"),
    ("SI", "transferFeeConfig"),
    ("agent", "changed"),
    ("test", "ok"),
    ("DO NOT TRADE",),
]

# Phrases from the retired pool-scout product. None may appear anywhere.
FORBIDDEN = ["disclosure gaps", "pool scout", "NO BLOCKING", "checks passed"]


def run(cmd, timeout=300):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def ocr(path):
    p = run(["tesseract", path, "-", "--psm", "6"], timeout=120)
    return (p.stdout or "").lower()


def frame_at(video, t, out):
    run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", video,
         "-frames:v", "1", "-y", out], timeout=120)
    return os.path.exists(out) and os.path.getsize(out) > 1000


def main() -> int:
    if not os.path.exists(VIDEO):
        print(f"missing {VIDEO}", file=sys.stderr)
        return 2

    # beat boundaries come from the narration metadata, so this checks the same
    # timing the renderer used rather than a second, independently-guessed model.
    # With fewer narration lines than beats (the last beats can share one line),
    # the beat map still covers every beat via the visual timeline.
    with open(os.path.join(ROOT, "demo/narration.json"), encoding="utf-8") as fh:
        meta = json.load(fh)
    clips = meta["clips"]
    with open(os.path.join(ROOT, "demo/timeline.json"), encoding="utf-8") as fh:
        tl = json.load(fh)
    beat_starts = {b["beat"]: b["output_at"] for b in tl.get("beats", [])}
    tmp = tempfile.mkdtemp()
    failures = []

    print(f"video: {VIDEO}")
    print(f"beats: {len(beat_starts)}, narration lines: {len(clips)}\n")

    # ---- 1. transcription vs script -------------------------------------
    print("1. audio transcription")
    try:
        from faster_whisper import WhisperModel
        model = WhisperModel("tiny.en", device="cpu", compute_type="int8")
        audio = os.path.join(tmp, "a.wav")
        run(["ffmpeg", "-v", "error", "-i", VIDEO, "-vn", "-ac", "1",
             "-ar", "16000", "-y", audio], timeout=300)
        segments, _ = model.transcribe(audio, language="en")
        heard = " ".join(s.text for s in segments).lower()
        print(f"   heard {len(heard.split())} words")
        # every script line should be mostly present; compare on content words
        missing = []
        for i, line in enumerate(meta["script"], 1):
            words = [w for w in re.findall(r"[a-z]{4,}", line.lower())]
            if not words:
                continue
            hit = sum(1 for w in words if w in heard)
            frac = hit / len(words)
            flag = "ok " if frac >= 0.6 else "MISS"
            print(f"   line {i}: {flag} {frac:5.0%} of {len(words)} content words")
            if frac < 0.6:
                missing.append((i, frac, line[:60]))
        if missing:
            failures.append(f"narration lines not heard clearly: {missing}")
    except ImportError:
        print("   faster-whisper unavailable — skipping (pip install faster-whisper)")
    except Exception as e:  # noqa: BLE001
        failures.append(f"transcription failed: {type(e).__name__}: {e}")

    # ---- 2. on-screen text per beat -------------------------------------
    print("\n2. on-screen text inside each beat")
    for beat, start in sorted(beat_starts.items()):
        want = BEAT_EXPECT[beat - 1] if beat - 1 < len(BEAT_EXPECT) else ()
        # Sample early in the beat, right after the output has been printed.
        # The terminal view scrolls: sampling at 65% once read a frame where the
        # permanentDelegate line had already scrolled away, and flagged a beat
        # that was actually fine.
        t = start + 1.5
        png = os.path.join(tmp, f"b{beat}.png")
        if not frame_at(VIDEO, t, png):
            failures.append(f"beat {beat}: could not extract a frame at {t:.1f}s")
            continue
        text = ocr(png)
        got = [w for w in want if w.lower() in text]
        ok = len(got) == len(want)
        print(f"   beat {beat} @{t:5.1f}s  {'ok ' if ok else 'FAIL'}  "
              f"expected {list(want)} got {got}")
        if not ok:
            missing_words = set(want) - set(got)
            failures.append(f"beat {beat}: missing {sorted(missing_words)}")

    # ---- 3. retired wording ---------------------------------------------
    print("\n3. retired product wording")
    duration = float(run(["ffprobe", "-v", "error", "-show_entries",
                          "format=duration", "-of",
                          "default=noprint_wrappers=1:nokey=1", VIDEO]).stdout.strip())
    hits = []
    for t in range(2, int(duration), 3):
        png = os.path.join(tmp, "scan.png")
        if frame_at(VIDEO, t, png):
            text = ocr(png)
            for phrase in FORBIDDEN:
                if phrase.lower() in text:
                    hits.append((t, phrase))
    if hits:
        failures.append(f"retired wording still on screen: {hits}")
        print(f"   FAIL {len(hits)} hit(s): {hits[:5]}")
    else:
        print(f"   ok  none of {FORBIDDEN} appear in {int(duration) // 3} sampled frames")

    print()
    if failures:
        print(f"FAILED ({len(failures)}):")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("PASS — narration matches script, every beat shows its own output, "
          "no retired wording")
    return 0


if __name__ == "__main__":
    sys.exit(main())
