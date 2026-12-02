"""Report renderers — Markdown memo and JSON.

The memo format is the deliverable a judge or trader actually reads. Rules:

  * every number carries its source inline, as CoinGecko's attribution guide
    requires, and the footnote block repeats the endpoint
  * findings are ordered by severity, never by the order the code happened to
    run them
  * the disclosure-gap section is not optional — an audit that says "no problems
    found" while silently missing holder data is worse than no audit
"""
from __future__ import annotations

import datetime

from .crosscheck import (
    ATTRIBUTION_LINK,
    ATTRIBUTION_POWERED,
    ATTRIBUTION_TEXT,
    LABEL_DISCLOSURE,
)

SEV_BADGE = {
    "critical": "🔴 CRITICAL",
    "high": "🟠 HIGH",
    "medium": "🟡 MEDIUM",
    "low": "⚪ LOW",
    "info": "🟢 OK",
}


def _usd(v) -> str:
    if v is None:
        return "unknown"
    if v >= 1_000_000_000:
        return f"${v/1_000_000_000:.2f}B"
    if v >= 1_000_000:
        return f"${v/1_000_000:.2f}M"
    if v >= 1_000:
        return f"${v/1_000:.0f}k"
    return f"${v:.2f}"


def _verdict_line(rep: dict) -> str:
    if rep.get("blocked"):
        return "**DO NOT TRADE** — a critical control is still with the deployer."
    worst = rep.get("worst")
    if worst in ("high",):
        return "**HIGH RISK** — tradeable only at a size you can lose entirely."
    if worst in ("medium",):
        return "**CAUTION** — no blocking flaw found, but exit conditions are poor."
    return "**NO BLOCKING FINDING** — checks passed on the evidence available below."


def memo(rep: dict) -> str:
    """Single-token Markdown memo."""
    sym = rep.get("symbol") or "?"
    name = rep.get("name") or ""
    mint = rep["mint"]
    chain = rep.get("chain") or {}
    market = rep.get("market") or {}
    counts = rep.get("counts") or {}
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    lines = []
    title = f"# {sym}" + (f" — {name}" if name else "")
    lines.append(title)
    lines.append("")
    lines.append(f"`{mint}`  ·  audited {now}")
    lines.append("")
    lines.append(_verdict_line(rep))
    lines.append("")

    # Headline facts, each with its source.
    supply = chain.get("supply_ui")
    price = market.get("price_usd")
    liq = market.get("liquidity_usd")
    lines.append("| | |")
    lines.append("|---|---|")
    issuer = chain.get("issuer_class")
    issuer_src = chain.get("issuer_class_source")
    if issuer:
        src_note = "measured" if issuer_src == "measured" else "curated registry — assertion, not measurement"
        lines.append(f"| Issuer class | `{issuer}` _({src_note})_ |")
    if supply:
        lines.append(f"| On-chain supply | {supply:,.0f} {sym} _(Solana RPC)_ |")
    if price:
        lines.append(f"| Price | {_usd(price)} _(CoinGecko)_ |")
    if liq is not None:
        lines.append(f"| DEX liquidity | {_usd(liq)} _(CoinGecko)_ |")
    else:
        lines.append("| DEX liquidity | unknown — CoinGecko returned no pool _(unavailable)_ |")
    lines.append("")

    if counts:
        c = " · ".join(f"{SEV_BADGE.get(k, k)} {v}" for k, v in counts.items() if v)
        lines.append(f"**Findings:** {c}")
        lines.append("")

    # Findings by severity.
    lines.append("## Findings")
    lines.append("")
    for f in rep.get("findings") or []:
        badge = SEV_BADGE.get(f["severity"], f["severity"])
        lines.append(f"### {badge} — {f['headline']}")
        lines.append("")
        lines.append(f["detail"])
        ev = f.get("evidence") or {}
        if ev:
            pairs = ", ".join(f"`{k}`={v}" for k, v in ev.items() if v is not None)
            lines.append("")
            lines.append(f"_Evidence:_ {pairs}")
        lines.append("")
        if f.get("reproduce"):
            lines.append(f"_Reproduce:_ {f['reproduce']}")
            lines.append("")

    gaps = rep.get("disclosure_gaps") or []
    if gaps:
        lines.append("## What this audit does not know")
        lines.append("")
        for g in gaps:
            lines.append(f"- {g}")
        lines.append("")

    lines.append("## Sources")
    lines.append("")
    lines.append("- Solana RPC `getAccountInfo` (jsonParsed) — mint authority, freeze authority, supply")
    lines.append("- Solana RPC `getTokenLargestAccounts` — holder concentration")
    lines.append(f"- CoinGecko `/onchain/networks/solana/tokens/{mint}` — price, FDV, reserve")
    lines.append("")
    lines.append(f"_{ATTRIBUTION_TEXT} — {ATTRIBUTION_LINK}_")
    lines.append(f"_{ATTRIBUTION_POWERED}. Ledger state read from Solana mainnet-beta._")
    lines.append(f"_{LABEL_DISCLOSURE}_")
    return "\n".join(lines)


def brief(reps: list[dict], mode: str) -> str:
    """Multi-token Telegram/Discord brief."""
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    blocked = [r for r in reps if r.get("blocked")]
    lines = [
        f"*Solana pool scout* — {now}",
        f"_candidates: {len(reps)} · source: {mode}_",
        "",
    ]
    if blocked:
        lines.append(f"🔴 *{len(blocked)} blocked* by on-chain controls:")
        for r in blocked:
            auth = (r.get("chain") or {}).get("mint_authority")
            liq = (r.get("market") or {}).get("liquidity_usd")
            lines.append(
                f"  • *{r.get('symbol') or r['mint'][:6]}* — "
                f"mint auth live, {_usd(liq)} liquidity"
            )
        lines.append("")

    clean = [r for r in reps if not r.get("blocked")]
    if clean:
        lines.append(f"🟢 *{len(clean)} clear* on the checks run:")
        for r in clean[:8]:
            liq = (r.get("market") or {}).get("liquidity_usd")
            worst = r.get("worst")
            mark = "⚠️" if worst in ("high", "medium") else "✅"
            lines.append(
                f"  {mark} *{r.get('symbol') or r['mint'][:6]}* — {_usd(liq)} liq, worst={worst}"
            )
        lines.append("")

    gaps = sum(len(r.get("disclosure_gaps") or []) for r in reps)
    if gaps:
        lines.append(f"_{gaps} disclosure gap(s) across the set — see full memos._")
    lines.append("")
    lines.append(f"_{ATTRIBUTION_TEXT} · {ATTRIBUTION_POWERED} · ledger via Solana RPC_")
    lines.append(f"_{LABEL_DISCLOSURE}_")
    return "\n".join(lines)
