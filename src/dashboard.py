"""Static dashboard generator — one self-contained HTML file, no framework.

Judges need to see the product, not read a CLI transcript. This renders a run
into a page built around the one property the project is about: **two planes,
side by side, and the disagreement between them**.

Each card shows what CoinGecko claimed, what the Solana ledger enforces, and
what groundtruth concluded. A missing value renders as `unknown`, never as a
blank that reads like zero — the same tri-state discipline the engine uses.

    python3 -m src.dashboard out/agent/latest.json -o out/index.html
"""
from __future__ import annotations

import argparse
import html
import json
import os
import sys

VERDICT_META = {
    "do not trade": ("#ff4d4f", "DO NOT TRADE", "crit"),
    "caution": ("#fa8c16", "CAUTION", "high"),
    "consistent": ("#3fb950", "CONSISTENT", ""),
    "inconclusive": ("#8c8c8c", "INCONCLUSIVE", "blind"),
}

SEV_META = {
    "critical": "#ff4d4f",
    "high": "#fa8c16",
    "medium": "#fadb14",
    "low": "#8c8c8c",
    "info": "#3fb950",
}

CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{background:#0b0e14;color:#e6edf3;font:14px/1.6 ui-monospace,SFMono-Regular,Menlo,monospace;
     padding:32px 24px;max-width:1180px;margin:0 auto}
h1{font-size:22px;font-weight:600;letter-spacing:-.4px}
h1 span{color:#3fb950}
.sub{color:#7d8590;font-size:12px;margin:6px 0 24px;line-height:1.9}
.sub code{background:#161b22;padding:2px 6px;border-radius:4px;color:#79c0ff}
.tally{display:flex;gap:18px;flex-wrap:wrap;margin:0 0 26px;font-size:12px}
.tally div span{font-size:18px;font-weight:700;margin-right:6px}
.grid{display:grid;gap:14px}
.card{background:#11161d;border:1px solid #21262d;border-radius:8px;padding:16px 18px}
.card.crit{border-color:#5c1f22;background:#170e10}
.card.high{border-color:#5c3a12;background:#171109}
.card.blind{border-color:#2d333b;background:#0f1319}
.head{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin-bottom:4px}
.sym{font-size:16px;font-weight:600}
.mint{color:#7d8590;font-size:11px;word-break:break-all}
.badge{font-size:10px;font-weight:700;padding:2px 8px;border-radius:10px;letter-spacing:.6px}
.reason{font-size:11.5px;color:#8b949e;margin:6px 0 14px;line-height:1.6}
.cmp{display:grid;grid-template-columns:170px 1fr 1fr;gap:0;font-size:12px;
     border:1px solid #21262d;border-radius:6px;overflow:hidden;margin-bottom:10px}
.cmp>div{padding:6px 10px;border-bottom:1px solid #161b22}
.cmp .hdr{background:#161b22;color:#7d8590;font-size:10px;letter-spacing:.5px;text-transform:uppercase}
.cmp .k{color:#7d8590}
.cmp .dis{color:#ff4d4f;font-weight:600}
.cmp .unk{color:#d29922}
.ext{margin:10px 0;font-size:11.5px;color:#8b949e}
.ext code{background:#161b22;padding:1px 5px;border-radius:3px;color:#79c0ff;font-size:11px}
.ext .haz{color:#ff4d4f}
.finding{border-left:2px solid #30363d;padding:7px 0 7px 12px;margin:7px 0;font-size:12px}
.finding .t{font-weight:600;margin-bottom:2px}
.finding .rule{color:#6e7681;font-size:10.5px}
.ev{margin-top:4px;font-size:10.5px;color:#6e7681;word-break:break-word}
footer{margin-top:32px;padding-top:16px;border-top:1px solid #21262d;color:#6e7681;font-size:11px;line-height:1.9}
footer a{color:#79c0ff}
"""


def _esc(v) -> str:
    return html.escape(str(v)) if v is not None else ""


def _tri(v) -> tuple[str, str]:
    """Return (text, css_class). Unknown is visually distinct from revoked,
    because collapsing them is the bug this project exists to avoid."""
    if v is None:
        return "unknown", "unk"
    return ("live" if v else "revoked"), ""


def _num(v) -> str:
    if v is None:
        return "—"
    try:
        return f"{float(v):,.0f}"
    except (TypeError, ValueError):
        return _esc(v)


def card(rep: dict) -> str:
    verdict = rep.get("verdict", "inconclusive")
    colour, label, cls = VERDICT_META.get(verdict, ("#8c8c8c", verdict.upper(), "blind"))
    claim = rep.get("claim") or {}
    ledger = rep.get("ledger") or {}
    sym = _esc(rep.get("symbol") or rep.get("mint", "")[:8])
    mint = _esc(rep.get("mint", ""))

    parts = [f'<div class="card {cls}">']
    parts.append(
        f'<div class="head"><span class="sym">{sym}</span>'
        f'<span class="badge" style="background:{colour}22;color:{colour}">{label}</span>'
        f'</div><div class="mint">{mint}</div>'
    )
    parts.append(f'<div class="reason">{_esc(rep.get("verdict_reason", ""))}</div>')

    # the two planes, side by side
    parts.append('<div class="cmp">')
    parts.append('<div class="hdr">fact</div>'
                 '<div class="hdr">CoinGecko claim</div>'
                 '<div class="hdr">Solana ledger</div>')

    for key, lbl in (("mint_authority", "mint authority"),
                     ("freeze_authority", "freeze authority")):
        ctext, ccls = _tri(claim.get(key))
        ltext, lcls = _tri(ledger.get(key))
        disagree = (claim.get(key) is not None and ledger.get(key) is not None
                    and claim[key] != ledger[key])
        if disagree:
            ccls = lcls = "dis"
        parts.append(
            f'<div class="k">{lbl}</div>'
            f'<div class="{ccls}">{ctext}</div>'
            f'<div class="{lcls}">{ltext}</div>'
        )

    parts.append(
        f'<div class="k">holders</div>'
        f'<div>{_num(claim.get("holders_count"))}</div>'
        f'<div>—</div>'
    )
    parts.append(
        f'<div class="k">supply</div>'
        f'<div>—</div>'
        f'<div>{_num(ledger.get("supply_ui"))}</div>'
    )
    parts.append('</div>')

    # Token-2022 extensions
    ext = ledger.get("extensions") or {}
    if ext.get("present"):
        hazards = {h["extension"] for h in ext.get("hazards") or []}
        unknown = {u["extension"] for u in ext.get("unknown") or []}
        chips = []
        for name in ext["present"]:
            if name in hazards:
                chips.append(f'<code class="haz">{_esc(name)}</code>')
            elif name in unknown:
                chips.append(f'<code class="unk">{_esc(name)}</code>')
            else:
                chips.append(f'<code>{_esc(name)}</code>')
        parts.append(f'<div class="ext">Token-2022 extensions: {" ".join(chips)}</div>')

    # findings, critical first (already sorted by the engine)
    for f in rep.get("findings") or []:
        sev = f.get("severity", "info")
        col = SEV_META.get(sev, "#8c8c8c")
        parts.append(
            f'<div class="finding" style="border-left-color:{col}">'
            f'<div class="t">{_esc(f.get("headline", ""))}</div>'
            f'<div class="rule">{sev.upper()} · {_esc(f.get("rule", ""))} · '
            f'owner groundtruth</div>'
        )
        if f.get("evidence"):
            ev = json.dumps(f["evidence"])
            if len(ev) > 220:
                ev = ev[:217] + "…"
            parts.append(f'<div class="ev">{_esc(ev)}</div>')
        parts.append('</div>')

    parts.append('</div>')
    return "".join(parts)


def render(scan: dict) -> str:
    reps = scan.get("reports") or []
    mode = _esc(scan.get("mode", "unknown"))
    stamp = _esc(scan.get("scanned_at", ""))

    counts = {k: sum(1 for r in reps if r.get("verdict") == k)
              for k in ("do not trade", "caution", "consistent", "inconclusive")}

    tally = "".join(
        f'<div style="color:{VERDICT_META[k][0]}"><span>{n}</span>{VERDICT_META[k][1]}</div>'
        for k, n in counts.items() if n
    )

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>groundtruth — aggregator audit</title>
<style>{CSS}</style></head><body>
<h1>groundtruth <span>— auditing the aggregator</span></h1>
<div class="sub">
CoinGecko publishes a claim. Solana is the authority. Each card shows what each
plane said, and where they disagree.<br>
run <code>{stamp}</code> · source <code>{mode}</code> · {len(reps)} token(s) audited
</div>
<div class="tally">{tally}</div>
<div class="grid">{''.join(card(r) for r in reps)}</div>
<footer>
<a href="https://www.geckoterminal.com" target="_blank" rel="noopener">On-chain data provided by GeckoTerminal</a>
&nbsp;·&nbsp; <a href="https://www.coingecko.com/en/api" target="_blank" rel="noopener">Powered by Coingecko API</a>
<br>
Ledger state read directly from Solana mainnet-beta
(<code>getAccountInfo</code> jsonParsed, <code>getTokenLargestAccounts</code>).
<br><br>
<strong>Verdicts, severity levels and rule names on this page are computed by
groundtruth, not fields returned by CoinGecko API.</strong>
A value shown as <em>unknown</em> means the source did not provide it — it is not
zero, and it is not a pass.
</footer>
</body></html>"""


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="render a run JSON into one HTML file")
    p.add_argument("scan_json")
    p.add_argument("-o", "--out", default="out/index.html")
    args = p.parse_args(argv)

    with open(args.scan_json, encoding="utf-8") as fh:
        scan = json.load(fh)

    doc = render(scan)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(doc)
    print(f"wrote {args.out} ({len(doc):,} bytes)", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
