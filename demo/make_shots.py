"""make_shots.py — render CLI output as PNG for the README.

Screenshots of a terminal are usually a screen capture; there is no terminal
emulator here, so these are rendered from real command output with the same
monospace grid the demo video uses. Content is real, presentation is clean.

    python3 demo/make_shots.py
"""
from __future__ import annotations

import os
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
FONT_BOLD_PATH = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"

BG = (11, 14, 20)
BAR = (17, 22, 29)
BORDER = (33, 38, 45)
FG = (230, 237, 243)
DIM = (125, 133, 144)
GRN = (82, 196, 26)
RED = (255, 77, 79)
YEL = (210, 153, 34)
CYA = (88, 166, 255)

LINE_H = 25
PAD = 28
COLS = 100


def run(cmd: str) -> str:
    p = subprocess.run(cmd, shell=True, cwd=ROOT, capture_output=True, text=True, timeout=300)
    return ((p.stdout or "") + (p.stderr or "")).rstrip("\n")


def colour_for(line: str):
    low = line.lower()
    if "do not trade" in low or "critical" in low or "blocked" in low:
        return RED
    if "no blocking finding" in low or "ok" == low.strip() or line.strip().startswith("✅"):
        return GRN
    if line.strip().startswith("$") or line.strip().startswith("▸"):
        return YEL
    if line.strip().startswith("#") or line.strip().startswith("##"):
        return CYA
    return FG


def shot(lines: list[str], title: str, out: str, cols: int = COLS):
    f_reg = ImageFont.truetype(FONT_PATH, 17)
    f_bar = ImageFont.truetype(FONT_BOLD_PATH, 17)

    wrapped: list[str] = []
    for ln in lines:
        if len(ln) <= cols:
            wrapped.append(ln)
        else:
            while len(ln) > cols:
                wrapped.append(ln[:cols])
                ln = "  " + ln[cols:]
            if ln:
                wrapped.append(ln)

    h = 48 + PAD * 2 + LINE_H * max(1, len(wrapped))
    img = Image.new("RGB", (1120, h), BG)
    d = ImageDraw.Draw(img)

    d.rectangle([0, 0, 1120, 48], fill=BAR)
    d.text((PAD, 14), title, font=f_bar, fill=FG)
    d.line([(0, 48), (1120, 48)], fill=BORDER)

    y = 48 + PAD - 6
    for ln in wrapped:
        d.text((PAD, y), ln, font=f_reg, fill=colour_for(ln))
        y += LINE_H

    d.rectangle([0, 0, 1119, h - 1], outline=BORDER)
    os.makedirs(os.path.dirname(os.path.join(ROOT, out)), exist_ok=True)
    img.save(os.path.join(ROOT, out))
    print(f"{out}  {img.size[0]}x{img.size[1]}  {len(lines)} lines")


def main() -> int:
    # 1. the money shot: dangerous token verdict
    out1 = run("python3 -m src.cli audit XsrstNGy7STAR22txNru2ahbEwdBadFJwYRCBNEQYBS --symbol CAHX")
    shot(["$ python3 -m src.cli audit XsrstNGy7STAR22txNru2ahbEwdBadFJwYRCBNEQYBS --symbol CAHX", ""]
         + out1.split("\n")[:30],
         "groundtruth — audit: a live mint authority", "screenshots/cli-dangerous.png")

    # 2. the contrast: same flag, real asset
    out2 = run("python3 -m src.cli audit EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v")
    shot(["$ python3 -m src.cli audit EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", ""]
         + out2.split("\n")[:18],
         "groundtruth — audit: same flag, governed issuer", "screenshots/cli-usdc.png")

    # 3. the suite, including the discrimination test
    out3 = run("python3 -m unittest tests.test_risk.TestIssuerClassification -v 2>&1")
    shot(["$ python3 -m unittest tests.test_risk.TestIssuerClassification -v", ""]
         + out3.split("\n"),
         "groundtruth — the discrimination test", "screenshots/tests.png", cols=COLS)

    return 0


if __name__ == "__main__":
    sys.exit(main())
