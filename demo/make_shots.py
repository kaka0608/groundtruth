"""make_shots.py — render real command output as PNG for the README.

Screenshots of a terminal are usually a screen capture; there is no terminal
emulator here, so these are rendered from real command output with the same
monospace grid the demo video uses. Content is real, presentation is clean.

The four shots map to the four claims in the README:

  cli-dangerous.png  a token where the claim is absent and the extensions bite
  cli-usdc.png       a token where the claim and the ledger agree
  agent-brief.png    the delta brief an agent sends on a schedule
  tests.png          the honesty tests, including the two regressions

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

# BRK.Bx: CoinGecko has no authority claim; the ledger has both live plus six
# hazard extensions. This is the case the product exists for.
BRKBX = "Xs6B6zawENwAbWVi7w92rjazLuAr5Az59qgWKcNb45x"
# SI: authorities revoked, but transferFeeConfig skims every transfer.
SI = "DEW9dSN6QpWyNthphCpMmAbZP1Q4cEKR9xQXAri98WDP"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"


def run(cmd: str) -> str:
    p = subprocess.run(cmd, shell=True, cwd=ROOT, capture_output=True, text=True, timeout=300)
    return ((p.stdout or "") + (p.stderr or "")).rstrip("\n")


def colour_for(line: str):
    low = line.lower()
    if "do not trade" in low or "critical" in low or "🔴" in line:
        return RED
    if "inconclusive" in low or "⚪" in line or "unknown" in low:
        return YEL
    if "consistent" in low or "🟢" in line or low.strip() == "ok" or "✅" in line:
        return GRN
    if line.strip().startswith("$"):
        return YEL
    if line.strip().startswith("#"):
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
    # 1. the money shot: claim absent, ledger live, six hazard extensions
    out1 = run(f"python3 -m src.cli audit {BRKBX} --symbol BRK.Bx")
    shot([f"$ python3 -m src.cli audit {BRKBX} --symbol BRK.Bx", ""]
         + out1.split("\n")[:34],
         "groundtruth — claim absent, ledger live, extensions block sales",
         "screenshots/cli-dangerous.png")

    # 2. the contrast: claim and ledger agree
    out2 = run(f"python3 -m src.cli audit {USDC}")
    shot([f"$ python3 -m src.cli audit {USDC}", ""]
         + out2.split("\n")[:20],
         "groundtruth — claim and ledger agree (the boring, honest case)",
         "screenshots/cli-usdc.png")

    # 3. the brief an agent actually sends
    brief_path = os.path.join(ROOT, "out/agent/brief.md")
    if os.path.exists(brief_path):
        with open(brief_path, encoding="utf-8") as fh:
            brief = fh.read().rstrip("\n")
        shot([l.rstrip() for l in brief.split("\n")],
             "groundtruth — the delta brief the agent sends on a schedule",
             "screenshots/agent-brief.png")
    else:
        print("skip agent-brief.png — run `agent --once` first", file=sys.stderr)

    # 4. the honesty tests
    out3 = run("python3 -m unittest tests.test_crosscheck -v 2>&1")
    shot(["$ python3 -m unittest tests.test_crosscheck -v", ""]
         + out3.split("\n")[:34],
         "groundtruth — the honesty tests (missing plane is not agreement)",
         "screenshots/tests.png")

    return 0


if __name__ == "__main__":
    sys.exit(main())
