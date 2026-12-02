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
import json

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

    def render(self, title: str = "groundtruth — aggregator audit",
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


_FRAMES_WRITTEN = 0


def push(out, frame: Image.Image, n: int = 1):
    """Write n identical frames — used for holds (reading time).

    Tracks the total so the caller can record *when* each piece of output
    actually appears on screen, in seconds. The narration is scheduled from that
    timeline: timing it from audio length alone put the first two narrations
    over frames that were still typing the command, with the output not yet
    visible.
    """
    global _FRAMES_WRITTEN
    raw = frame.tobytes()
    k = max(1, n)
    for _ in range(k):
        out.write(raw)
    _FRAMES_WRITTEN += k


def typewriter(out, frame: Frame, text: str, colour, hold_after: int = 0,
               chars_per_frame: int = 3, progress: str = "", pace: float = 1.0):
    """Type a line out character by character into the live frame.

    `pace` slows the typing as well as the hold. Pacing only the holds was not
    enough: typing dominates the runtime on long command lines, so the video
    came out at 55s while the narration needed 85s.
    """
    step = max(1, int(round(chars_per_frame / max(pace, 1e-6))))
    for i in range(0, len(text), step):
        seg = text[: i + step]
        preview = Frame()
        preview.lines = frame.lines + [(seg, colour)]
        push(out, preview.render(progress=progress), 1)
    frame.add(text, colour)
    push(out, frame.render(progress=progress), max(1, int(hold_after * pace)))


# Each beat: (narration, command). The command is executed for real, so every
# line on screen comes from an actual call during the recording. Nothing is a
# hand-written transcript.
#
# The story, in order:
#   1-2  what we thought we were building, and what killed it
#   3    the claim and the ledger agree — the boring case, reported as such
#   4-5  where they disagree, on a real token, with real numbers
#   6    the blind spot: Token-2022 hazards the claim cannot express
#   7    it runs on its own, remembers, and reports deltas
#   8    the honesty tests
#
# BRK.Bx and SI are not cherry-picked by hand into the video: they are found by
# demo_audit.py scanning trending_pools and megafilter. The mints are pinned
# here only so a re-record produces the same footage.
BRKBX = "Xs6B6zawENwAbWVi7w92rjazLuAr5Az59qgWKcNb45x"
SI = "DEW9dSN6QpWyNthphCpMmAbZP1Q4cEKR9xQXAri98WDP"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"

# Every command below makes a real call. Nothing in this file may print a
# hardcoded result — the track rules say fabricated results disqualify an entry,
# and a `python3 -c "print(...)"` sitting in a demo is exactly that, even when
# the text it prints happens to be true.
#
# The claim is the interesting half, so beat 2 shows the actual field the index
# returns rather than describing it.
CLAIM_CMD = (
    "python3 -c \"from src.coingecko import CoinGecko,SOLANA;"
    "from src.crosscheck import extract_claim;import os;"
    "c=extract_claim(CoinGecko(os.environ['COINGECKO_API_KEY']).token_info_full(SOLANA,'" + USDC + "'));"
    "t=lambda v:'unknown' if v is None else ('live' if v else 'revoked');"
    "print('  /tokens/{addr}/info -> mint=%s freeze=%s holders=%s'%(t(c['mint_authority']),t(c['freeze_authority']),format(c['holders_count'],',')))\""
)

VERDICT_CMD = (
    "python3 -c \"import os;from src.coingecko import CoinGecko;"
    "from src.solana_rpc import SolanaRpc;from src.agent import audit_one;"
    "r=audit_one(CoinGecko(os.environ['COINGECKO_API_KEY']),SolanaRpc(),'" + USDC + "',symbol='USDC');"
    "print('  verdict = %s -- %s'%(r['verdict'],r['verdict_reason']))\""
)

SUMMARY_CMD = (
    "python3 -c \"import os;from src.coingecko import CoinGecko;"
    "from src.solana_rpc import SolanaRpc;from src.agent import audit_one;"
    "cg=CoinGecko(os.environ['COINGECKO_API_KEY']);rpc=SolanaRpc();"
    "[print('  %-7s %-13s claim=%-5s ledger=%-5s critical=%d'%(s,"
    "(r:=audit_one(cg,rpc,m,symbol=s))['verdict'],"
    "'read' if r['claim'] else 'blind','read' if r['ledger'] else 'blind',"
    "sum(1 for f in r['findings'] if f['severity']=='critical'))) "
    "for m,s in [('" + USDC + "','USDC'),('" + BRKBX + "','BRK.Bx'),('" + SI + "','SI')]]\""
)

BEATS = [
    ("CoinGecko now publishes mint and freeze authority itself.",
     "python3 -m src.cli audit " + USDC + " | head -14"),
    ("So 'we read the chain' is not a product. The audit is.",
     CLAIM_CMD),
    ("USDC: Circle holds both authorities, the claim is accurate, verdict consistent.",
     VERDICT_CMD),
    ("BRK.Bx: the index has no authority claim at all.",
     "python3 -m src.cli audit " + BRKBX + " --symbol BRK.Bx | head -12"),
    ("The ledger says both are live, and six extensions say you may not be able to sell.",
     "python3 -m src.cli audit " + BRKBX + " --symbol BRK.Bx | grep -E '^###|critical' | head -8"),
    ("SI: authorities revoked, but transferFeeConfig skims every transfer.",
     "python3 -m src.cli audit " + SI + " --symbol SI | head -11"),
    ("It runs on cron, remembers what it saw, and reports only what changed.",
     "python3 -m src.cli agent --once --limit 4 --out out/agent --no-notify 2>&1 | tail -3"),
    ("A missing plane is not agreement. Two regressions pin that shut.",
     "python3 -m unittest tests.test_crosscheck -v 2>&1 | tail -6"),
    ("Two planes, one comparison. Every number traceable to the call that produced it.",
     SUMMARY_CMD),
]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fast", action="store_true")
    ap.add_argument("--pace", type=float, default=1.0,
                    help="multiplier on all hold durations; use 1.6 to fit the "
                         "narrated cut, which runs ~85s against the silent ~53s")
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

    # Reset per run. The counter is module-global so push() can see it, which
    # means it survives across calls to main() — build_video.py records several
    # passes in one process, and without this reset the second pass's timeline
    # starts at the first pass's total, tripling every anchor.
    global _FRAMES_WRITTEN
    _FRAMES_WRITTEN = 0

    # `scale` is the typing/transition speed; `pace` stretches the holds so the
    # on-screen text stays up long enough to be read — and long enough for the
    # narration track to sit on top of it without the segments colliding.
    scale = 0.35 if args.fast else 1.0
    pace = args.pace
    total = len(BEATS)

    def hold(sec):
        push(proc.stdin, frame.render(progress=prog), max(1, int(FPS * sec * scale * pace)))

    # Optional: per-beat hold durations from the narration. The renderer and the
    # narrator must agree on pacing or the narration drifts behind the visuals —
    # holding each output for exactly as long as its line takes to say keeps the
    # screen showing the beat being described. add_narration.py writes this file
    # (it has to synthesise before it can know); a missing file falls back to the
    # fixed hold, which is what a silent cut uses.
    holds_path = os.path.join(ROOT, "demo/narration-lengths.json")
    beat_holds = None
    if os.path.exists(holds_path):
        with open(holds_path, encoding="utf-8") as fh:
            beat_holds = json.load(fh).get("holds")
        if not beat_holds or len(beat_holds) < len(BEATS):
            print(f"{holds_path} does not cover all {len(BEATS)} beats — "
                  f"using default holds", file=sys.stderr)
            beat_holds = None

    frame = Frame()
    prog = ""
    timeline = []   # when each beat's *output* becomes visible, in seconds

    # opening
    frame.add("groundtruth", GRN)
    frame.add("auditing the aggregator", DIM)
    frame.add("")
    hold(1.2)

    for i, (narration, command) in enumerate(BEATS, 1):
        prog = f"{i}/{total}"
        frame.add("")
        typewriter(proc.stdin, frame, f"▸ {narration}", CYA,
                   hold_after=int(FPS * 0.9 * scale), pace=pace,
                   chars_per_frame=6 if args.fast else 2, progress=prog)
        typewriter(proc.stdin, frame, f"$ {command}", YEL,
                   hold_after=int(FPS * 0.4 * scale), pace=pace,
                   chars_per_frame=4 if args.fast else 2, progress=prog)

        output = run(command)
        out_lines = list(wrap(output))
        # Record the moment the output starts appearing. Narration for this beat
        # is scheduled from here — anchoring it to the audio lengths instead put
        # the first two lines over frames that were still typing.
        timeline.append({"beat": i, "output_at": _FRAMES_WRITTEN / FPS,
                         "lines": len(out_lines)})
        for ln in out_lines[:26]:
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
        # hold the output: the narration length when known, else a fixed read
        hold_sec = (beat_holds[i - 1] + 0.35) if beat_holds else 1.6
        push(proc.stdin, frame.render(progress=prog),
             max(1, int(FPS * hold_sec * scale)))

    # closing
    frame.add("")
    frame.add("Two evidence planes. Every number traceable to the call that produced it.", GRN)
    hold(2.2)

    proc.stdin.close()
    proc.wait()
    print(f"wrote {outpath} ({os.path.getsize(outpath):,} bytes)")

    # Persist when each beat's output appears, so narration can be anchored to
    # the real visual timeline instead of guessing from audio lengths.
    tl_path = os.path.join(ROOT, "demo/timeline.json")
    with open(tl_path, "w", encoding="utf-8") as fh:
        json.dump({"fps": FPS, "frames": _FRAMES_WRITTEN,
                   "duration": _FRAMES_WRITTEN / FPS, "beats": timeline}, fh, indent=2)
    print(f"wrote {tl_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
