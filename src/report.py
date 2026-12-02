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
    """Multi-token brief for Telegram/Discord.

    Accepts both shapes it can be handed:

      * a crosscheck result — `{mint, symbol, verdict, claim, ledger, findings}`,
        which is what the agent produces, and
      * the legacy scan result — `{blocked, worst, chain, market}`.

    The legacy shape used to be described here as "N blocked by on-chain
    controls". That framing went away with the pool-scout product: an authority
    being live was never the interesting question once CoinGecko started
    publishing the authority itself. Both shapes are rendered through the same
    verdict vocabulary so a brief can never contradict the memo for the same
    token.
    """
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    def verdict_of(r: dict) -> str:
        if r.get("verdict"):
            return r["verdict"]
        # legacy scan rows have no verdict; blocked is the closest thing
        if r.get("blocked"):
            return "do not trade"
        return "caution" if r.get("worst") in ("high", "medium") else "consistent"

    buckets: dict[str, list[dict]] = {}
    for r in reps:
        buckets.setdefault(verdict_of(r), []).append(r)

    lines = [
        f"*groundtruth — aggregator audit* — {now}",
        f"_{len(reps)} token(s) · source: {mode}_",
        "",
    ]

    # Report in descending order of what the reader should act on first.
    for verdict, badge in (
        ("do not trade", "🔴"),
        ("caution", "🟡"),
        ("inconclusive", "⚪"),
        ("consistent", "🟢"),
    ):
        rows = buckets.get(verdict)
        if not rows:
            continue
        lines.append(f"{badge} *{len(rows)} {verdict}*")
        for r in rows[:8]:
            name = r.get("symbol") or (r.get("mint") or "?")[:6]
            bits = []
            if r.get("critical"):
                bits.append(f"{r['critical']} critical")
            if r.get("extensions"):
                bits.append(f"{r['extensions']} ext")
            chain = r.get("chain") or {}
            if chain.get("mint_authority"):
                bits.append(f"mint={chain['mint_authority']}")
            lines.append(f"  • *{name}*" + (f" — {', '.join(bits)}" if bits else ""))
        lines.append("")

    blind = buckets.get("inconclusive") or []
    if blind:
        lines.append(
            f"_{len(blind)} token(s) could not be compared — a plane was "
            f"unreadable. That is a blindness, not a pass._"
        )
        lines.append("")
    lines.append(f"_{ATTRIBUTION_TEXT} · {ATTRIBUTION_POWERED}_")
    lines.append(f"_{LABEL_DISCLOSURE}_")
    return "\n".join(lines)
