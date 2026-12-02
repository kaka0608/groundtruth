"""Static dashboard generator — one self-contained HTML file, no framework.

Judges need to see the product, not read a CLI transcript. This renders a scan
JSON into a page that keeps the one property the whole project is about: every
displayed number sits next to the endpoint that produced it.

    python3 -m src.dashboard out/scan.json -o out/index.html
"""
from __future__ import annotations

import argparse
import html
import json
import os
import sys

SEV_META = {
    "critical": ("#ff4d4f", "CRITICAL"),
    "high": ("#fa8c16", "HIGH"),
    "medium": ("#fadb14", "MEDIUM"),
    "low": ("#8c8c8c", "LOW"),
    "info": ("#52c41a", "OK"),
}

CSS = """
*{box-sizing:border-box;margin:0;padding:0}
body{background:#0b0e14;color:#e6edf3;font:14px/1.6 ui-monospace,SFMono-Regular,Menlo,monospace;
     padding:32px 24px;max-width:1180px;margin:0 auto}
h1{font-size:22px;font-weight:600;letter-spacing:-.4px}
h1 span{color:#52c41a}
.sub{color:#7d8590;font-size:12px;margin:6px 0 28px;line-height:1.8}
.sub code{background:#161b22;padding:2px 6px;border-radius:4px;color:#79c0ff}
.grid{display:grid;gap:14px}
.card{background:#11161d;border:1px solid #21262d;border-radius:8px;padding:16px 18px}
.card.crit{border-color:#5c1f22;background:#170e10}
.card.high{border-color:#5c3a12;background:#171109}
.head{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;margin-bottom:10px}
.sym{font-size:16px;font-weight:600}
.mint{color:#7d8590;font-size:11px;word-break:break-all}
.badge{font-size:10px;font-weight:700;padding:2px 8px;border-radius:10px;letter-spacing:.6px}
.verdict{font-size:12px;color:#c9d1d9;margin:8px 0 12px}
.fact{display:grid;grid-template-columns:150px 1fr;gap:2px 12px;font-size:12px;margin-bottom:10px}
.k{color:#7d8590}
.src{color:#3fb950;font-size:10px;opacity:.85}
.finding{border-left:2px solid #30363d;padding:8px 0 8px 12px;margin:8px 0;font-size:12px}
.finding .t{font-weight:600;margin-bottom:3px}
.finding .d{color:#8b949e;font-size:11.5px;line-height:1.65}
.ev{margin-top:5px;font-size:10.5px;color:#6e7681;word-break:break-word}
.gap{margin-top:12px;padding-top:10px;border-top:1px dashed #21262d;font-size:11px;color:#8b949e}
.gap b{color:#d29922;font-weight:600}
footer{margin-top:32px;padding-top:16px;border-top:1px solid #21262d;color:#6e7681;font-size:11px;line-height:1.9}
"""


def _usd(v):
    if v is None:
        return "unknown"
    if v >= 1_000_000_000:
        return f"${v/1_000_000_000:.2f}B"
    if v >= 1_000_000:
        return f"${v/1_000_000:.2f}M"
    if v >= 1_000:
        return f"${v/1_000:.0f}k"
    return f"${v:.2f}"


def _verdict_text(rep):
    if rep.get("blocked"):
        return "DO NOT TRADE — a critical control is still with the deployer."
    worst = rep.get("worst")
    if worst == "high":
        return "HIGH RISK — tradeable only at a size you can lose entirely."
    if worst == "medium":
        return "CAUTION — no blocking flaw, but exit conditions are poor."
    return "NO BLOCKING FINDING — checks passed on the evidence available."


def card(rep: dict) -> str:
    worst = rep.get("worst", "info")
    colour, label = SEV_META.get(worst, ("#8c8c8c", worst.upper()))
    cls = "card"
    if rep.get("blocked"):
        cls += " crit"
    elif worst == "high":
        cls += " high"

    chain = rep.get("chain") or {}
    market = rep.get("market") or {}
    sym = html.escape(rep.get("symbol") or rep["mint"][:8])
    name = html.escape(rep.get("name") or "")
    sym_disp = f"{sym}" + (f' <span class="mint">{name}</span>' if name else "")

    parts = [f'<div class="{cls}">']
    parts.append(
        f'<div class="head"><span class="sym">{sym_disp}</span>'
        f'<span class="badge" style="background:{colour}22;color:{colour}">{label}</span>'
        f'<span class="mint">{html.escape(rep["mint"])}</span></div>'
    )
    parts.append(f'<div class="verdict">{html.escape(_verdict_text(rep))}</div>')

    parts.append('<div class="fact">')
    issuer = chain.get("issuer_class")
    if issuer:
        src = chain.get("issuer_class_source")
        tag = "measured" if src == "measured" else "registry"
        parts.append(
            f'<div class="k">issuer class</div><div>{issuer} '
            f'<span class="src">({tag})</span></div>'
        )
    supply = chain.get("supply_ui")
    if supply is not None:
        parts.append(
            f'<div class="k">on-chain supply</div><div>{supply:,.0f} '
            f'<span class="src">getAccountInfo</span></div>'
        )
    if market.get("price_usd"):
        parts.append(
            f'<div class="k">price</div><div>{_usd(market["price_usd"])} '
            f'<span class="src">coingecko /onchain/tokens</span></div>'
        )
    liq = market.get("liquidity_usd")
    if liq is None:
        parts.append(
            '<div class="k">dex liquidity</div>'
            '<div>unknown <span class="src">coingecko unavailable</span></div>'
        )
    else:
        parts.append(
            f'<div class="k">dex liquidity</div><div>{_usd(liq)} '
            f'<span class="src">coingecko pools</span></div>'
        )
    parts.append("</div>")

    for f in rep.get("findings") or []:
        c, _ = SEV_META.get(f["severity"], ("#8c8c8c", f["severity"]))
        ev = f.get("evidence") or {}
        evtxt = ""
        if ev:
            pairs = ", ".join(f"{k}={v}" for k, v in ev.items() if v is not None)
            if pairs:
                evtxt = f'<div class="ev">{html.escape(pairs[:220])}</div>'
        parts.append(
            f'<div class="finding" style="border-left-color:{c}">'
            f'<div class="t" style="color:{c}">{html.escape(f["headline"])}</div>'
            f'<div class="d">{html.escape(f["detail"][:420])}</div>{evtxt}</div>'
        )

    gaps = rep.get("disclosure_gaps") or []
    if gaps:
        parts.append(
            '<div class="gap"><b>Disclosure gaps:</b> '
            + html.escape("; ".join(gaps))
            + "</div>"
        )
    parts.append("</div>")
    return "".join(parts)


def render(scan: dict) -> str:
    reps = scan.get("reports") or []
    mode = scan.get("mode", "?")
    blocked = sum(1 for r in reps if r.get("blocked"))
    clean = len(reps) - blocked

    body = "".join(card(r) for r in reps)
    return f"""<!doctype html>
<html><head><meta charset="utf-8">
<title>groundtruth — Solana pool scout</title>
<style>{CSS}</style></head>
<body>
<h1>groundtruth <span>·</span> on-chain verified Solana pool scout</h1>
<div class="sub">
{candidates_line(reps, mode, blocked, clean)}
Two evidence planes per token: <code>CoinGecko DEX pools</code> for what the market believes,
<code>Solana RPC</code> for what the ledger enforces. Every number carries its source.
</div>
<div class="grid">{body}</div>
<footer>
<a href="https://www.geckoterminal.com" target="_blank" rel="noopener">On-chain data provided by GeckoTerminal</a>
&nbsp;·&nbsp; <a href="https://www.coingecko.com/en/api" target="_blank" rel="noopener">Powered by Coingecko API</a>
<br>
Ledger state read directly from Solana mainnet-beta
(<code>getAccountInfo</code>, <code>getTokenLargestAccounts</code>).
<br><br>
<strong>Verdicts, severity levels and rule names on this page are computed by
groundtruth, not fields returned by CoinGecko API.</strong>
Verdicts are conditioned on issuer scale: a live mint authority is normal issuer
policy on a deep asset and a live hazard on a thin one. The class and whether it
was measured or looked up is printed on every card.
</footer>
</body></html>"""


def candidates_line(reps, mode, blocked, clean):
    parts = [
        f"{len(reps)} candidates",
        f"source <code>{html.escape(mode)}</code>",
    ]
    if blocked:
        parts.append(f'<span style="color:#ff4d4f">{blocked} blocked</span>')
    if clean:
        parts.append(f'<span style="color:#52c41a">{clean} clear</span>')
    return " · ".join(parts)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="groundtruth.dashboard")
    p.add_argument("scan_json")
    p.add_argument("-o", "--out", default="out/index.html")
    args = p.parse_args(argv)

    with open(args.scan_json, encoding="utf-8") as fh:
        scan = json.load(fh)

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(render(scan))
    print(f"wrote {args.out} ({os.path.getsize(args.out):,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
