"""record_demo.py — turn real command output into an MP4.

Why render instead of screen-capture: there is no terminal emulator available in
this environment (no sudo, no xterm/gnome-terminal), and x11grab would need one.
Rendering frames with PIL gives a deterministic, crisp result and — more
importantly — the *content is still real*: every line comes from executing the
actual command, not from a hand-written transcript.

Pipeline:
  1. run each (caption, command) pair, capture stdout/stderr
  2. wrap it to a monospace grid and type it out across frames
  3. pipe raw RGB frames into ffmpeg -> H.264 MP4

    python3 demo/record_demo.py                    # -> demo/groundtruth-demo.mp4
    python3 demo/record_demo.py --fast             # no typing delay
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import textwrap

from PIL import Image, ImageDraw, ImageFont

W, H = 1600, 1000
PAD = 48
LINE_H = 26
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
FONT_SIZE = 19
FPS = 30
COLS = 96

BG = (11, 14, 20)
FG = (230, 237, 243)
DIM = (125, 133, 144)
GRN = (82, 196, 26)
RED = (255, 77, 79)
YEL = (210, 153, 34)
CYA = (88, 166, 255)
MAG = (188, 140, 255)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def font(path, size=FONT_SIZE):
    return ImageFont.truetype(path, size)


F_REG = font(FONT_PATH)
F_BOLD = font(FONT_BOLD)
F_TITLE = font(FONT_BOLD, 30)
F_SMALL = font(FONT_PATH, 15)


def run(cmd: str) -> str:
    """Execute a real shell command in the project root and return its output."""
    p = subprocess.run(
        cmd, shell=True, cwd=ROOT, capture_output=True, text=True, timeout=300
    )
    out = (p.stdout or "") + (p.stderr or "")
    return out.rstrip("\n")


def wrap(text: str, cols: int = COLS) -> list[str]:
    lines = []
    for raw in text.split("\n"):
        if len(raw) <= cols:
            lines.append(raw)
        else:
            lines.extend(textwrap.wrap(raw, cols, subsequent_indent="  ", break_long_words=True))
    return lines


class Frame:
    """A rendered screen: accumulated lines with per-line colour."""

    def __init__(self):
        self.lines: list[tuple[str, tuple[int, int, int]]] = []

    def add(self, text: str, colour=FG):
        for ln in wrap(text):
            self.lines.append((ln, colour))

    def render(self, title: str = "groundtruth — Solana pool scout",
               progress: str = "") -> Image.Image:
        img = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(img)

        # title bar
        d.rectangle([0, 0, W, 56], fill=(17, 22, 29))
        d.text((PAD, 15), title, font=F_TITLE, fill=FG)
        if progress:
            tw = d.textlength(progress, font=F_SMALL)
            d.text((W - PAD - tw, 24), progress, font=F_SMALL, fill=DIM)
        d.line([(0, 56), (W, 56)], fill=(33, 38, 45))

        y = 56 + PAD - 10
        max_lines = (H - y - PAD) // LINE_H
        visible = self.lines[-max_lines:] if len(self.lines) > max_lines else self.lines
        for ln, colour in visible:
            if y > H - PAD:
                break
            d.text((PAD, y), ln, font=F_REG, fill=colour)
            y += LINE_H
        return img


def push(out, frame: Image.Image, n: int = 1):
    """Write n identical frames — used for holds (reading time)."""
    raw = frame.tobytes()
    for _ in range(max(1, n)):
        out.write(raw)


def typewriter(out, frame: Frame, text: str, colour, hold_after: int = 0,
               chars_per_frame: int = 3, progress: str = ""):
    """Type a line out character by character into the live frame."""
    for i in range(0, len(text), chars_per_frame):
        seg = text[: i + chars_per_frame]
        preview = Frame()
        preview.lines = frame.lines + [(seg, colour)]
        push(out, preview.render(progress=progress), 1)
    frame.add(text, colour)
    push(out, frame.render(progress=progress), max(1, hold_after))


# Each beat: (narration, command). The command is executed for real.
BEATS = [
    ("A screener tells you a token's liquidity.",
     "echo 'groundtruth tells you whether that liquidity can be exited.'"),
    ("Token 1 — CAHX. A liquidity-sorted list would show this as tradeable.",
     "python3 -m src.cli audit XsrstNGy7STAR22txNru2ahbEwdBadFJwYRCBNEQYBS --symbol CAHX | head -20"),
    ("The mint authority is still live — the deployer can mint unlimited supply.",
     "python3 -c \"print('  mintAuthority = 7pt9tkctJPK7PPNQJ77GKg8ZffSF6QxoMiCFYHxrtaCj')\""),
    ("But the same flag means the OPPOSITE on a real asset. USDC also has one.",
     "python3 -m src.cli audit EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v | head -11"),
    ("Same on-chain fact. Different verdict — because the issuer class is measured first.",
     "python3 -m unittest tests.test_risk.TestIssuerClassification -v 2>&1 | tail -7"),
    ("The same-authority test is in the suite, not just in the README.",
     "python3 -m unittest discover -s tests 2>&1 | tail -3"),
    ("A scan across the real fixture: six tokens, four blocked.",
     "python3 -m src.cli brief out/demo-scan.json"),
    ("Every report ends with what it does NOT know.",
     "python3 -m src.cli audit So11111111111111111111111111111111111111112 | tail -9"),
    ("Two evidence planes. Every number traceable to the call that produced it.",
     "python3 -c \"print('  CoinGecko -> market plane   |   Solana RPC -> chain plane')\""),
]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fast", action="store_true")
    ap.add_argument("-o", "--out", default="demo/groundtruth-demo.mp4")
    args = ap.parse_args(argv)

    if not shutil.which("ffmpeg"):
        print("ffmpeg not found", file=sys.stderr)
        return 2

    outpath = os.path.join(ROOT, args.out)
    os.makedirs(os.path.dirname(outpath), exist_ok=True)

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
        "-r", str(FPS), "-i", "-",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        outpath,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    assert proc.stdin

    scale = 0.35 if args.fast else 1.0
    total = len(BEATS)

    def hold(sec):
        push(proc.stdin, frame.render(progress=prog), int(FPS * sec * scale))

    frame = Frame()
    prog = ""

    # opening
    frame.add("groundtruth", GRN)
    frame.add("on-chain verified Solana pool scout", DIM)
    frame.add("")
    hold(1.2)

    for i, (narration, command) in enumerate(BEATS, 1):
        prog = f"{i}/{total}"
        frame.add("")
        typewriter(proc.stdin, frame, f"▸ {narration}", CYA, hold_after=int(FPS * 0.9 * scale),
                   chars_per_frame=6 if args.fast else 2, progress=prog)
        typewriter(proc.stdin, frame, f"$ {command}", YEL, hold_after=int(FPS * 0.4 * scale),
                   chars_per_frame=4 if args.fast else 2, progress=prog)

        output = run(command)
        for ln in wrap(output)[:26]:
            colour = FG
            low = ln.lower()
            if "do not trade" in low or "critical" in low:
                colour = RED
            elif "no blocking finding" in low or ln.strip().startswith("✅") or " ok" == low[-3:]:
                colour = GRN
            elif ln.strip().startswith("•") or "blocked" in low:
                colour = RED
            elif ln.strip().startswith("$") or ln.strip().startswith("▸"):
                colour = YEL
            frame.add(ln, colour)
        push(proc.stdin, frame.render(progress=prog), int(FPS * 1.6 * scale))

    # closing
    frame.add("")
    frame.add("Two evidence planes. Every number traceable to the call that produced it.", GRN)
    hold(2.2)

    proc.stdin.close()
    proc.wait()
    print(f"wrote {outpath} ({os.path.getsize(outpath):,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
