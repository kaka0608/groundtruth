"""groundtruth.crosscheck — the audit of the aggregator.

The premise changed once CoinGecko shipped `mint_authority` and
`freeze_authority` in `/onchain/networks/{net}/tokens/{addr}/info`. Reading the
mint account over Solana RPC is no longer a *differentiator* on its own — the
aggregator does it too.

That does not make the RPC read useless. It changes what it is for. CoinGecko
publishes a *claim*; Solana RPC is the *authority*. This module compares them
and reports the cases where they disagree. An aggregator cannot audit itself,
and a stale index is indistinguishable from a lie until something independent
reads the ledger.

The comparison is deliberately three-way, not two-way:

    claim    CoinGecko /info      what the index says
    ledger   Solana RPC           what the chain enforces right now
    verdict  ours                 a claim about the OTHER TWO, not about the token

That distinction matters for honesty. A disagreement does not prove malice —
indexes lag, parsers break, RPC nodes fall behind. So each finding states the
disagreement and its likely cause, and never asserts fraud.

Attribution: both source planes are named on every finding, because a
disagreement is only meaningful when the reader knows who said what.
"""
from __future__ import annotations

import datetime
import json
import os

# Frasa atribusi resmi. Diambil dari
# https://brand.coingecko.com/resources/attribution-guide
# Untuk data on-chain, frasa yang diterima adalah salah satu dari ini.
ATTRIBUTION_TEXT = "On-chain data provided by GeckoTerminal"
ATTRIBUTION_LINK = "https://www.geckoterminal.com"
ATTRIBUTION_POWERED = "Powered by Coingecko API"

# Label verdict adalah milik kami, bukan field CoinGecko. Aturan hackathon
# meminta ini dinyatakan di UI (KIT.md §5).
LABEL_DISCLOSURE = (
    "Verdicts, severity levels and rule names on this page are computed by "
    "groundtruth, not fields returned by CoinGecko API."
)

_SEV_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}


def _norm_flag(value) -> bool | None:
    """CoinGecko returns mint_authority as the string 'yes'/'no' (and sometimes
    a boolean). RPC returns None when the authority is revoked.

    Returning None means *unknown*, which is different from False. Collapsing
    unknown into 'safe' is the single most dangerous bug this module can have,
    so the three states are kept distinct all the way to the renderer.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    s = str(value).strip().lower()
    if s in ("yes", "true", "1"):
        return True
    if s in ("no", "false", "0"):
        return False
    return None


def extract_claim(info_payload: dict) -> dict:
    """Pull the aggregator's safety claim out of a /tokens/{addr}/info response.

    Returns a dict with tri-state flags. A missing field stays None (unknown);
    it is never inferred from the absence of an error.
    """
    attrs = ((info_payload or {}).get("data") or {}).get("attributes") or {}
    holders = attrs.get("holders") or {}
    dist = holders.get("distribution_percentage") or {}

    def _pct(key):
        v = dist.get(key)
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    return {
        "source": "coingecko:/onchain/tokens/info",
        "mint_authority": _norm_flag(attrs.get("mint_authority")),
        "freeze_authority": _norm_flag(attrs.get("freeze_authority")),
        "holders_count": holders.get("count"),
        "top10_pct": _pct("top_10"),
        "gt_score": attrs.get("gt_score"),
        "developer_holding_pct": _pct_safe(attrs.get("developer_holding_percentage")),
        "is_honeypot": attrs.get("is_honeypot"),
        "name": attrs.get("name"),
        "symbol": attrs.get("symbol"),
        "holders_last_updated": holders.get("last_updated"),
    }


def _pct_safe(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def extract_ledger(chain: dict) -> dict:
    """Pull the same facts from the Solana RPC read.

    `chain['mint_authority']` is None when revoked, a base58 pubkey when live.
    """
    return {
        "source": "solana:getAccountInfo",
        "mint_authority": bool(chain.get("mint_authority")) if chain.get("parsed") else None,
        "freeze_authority": bool(chain.get("freeze_authority")) if chain.get("parsed") else None,
        "mint_authority_key": chain.get("mint_authority"),
        "freeze_authority_key": chain.get("freeze_authority"),
        "supply_ui": chain.get("supply_ui"),
        "decimals": chain.get("decimals"),
        "owner_program": chain.get("owner_program"),
        "parsed": chain.get("parsed"),
        "extensions": chain.get("extensions") or {"present": [], "hazards": [], "unknown": []},
    }


def _snake(name: str) -> str:
    """transferHook -> transfer_hook, for stable rule identifiers."""
    out = []
    for i, ch in enumerate(name):
        if ch.isupper() and i and not name[i - 1].isupper():
            out.append("_")
        out.append(ch.lower())
    return "".join(out)


def _finding(rule, severity, headline, detail, claim, ledger, evidence=None) -> dict:
    return {
        "rule": rule,
        "severity": severity,
        "headline": headline,
        "detail": detail,
        "claim": claim,
        "ledger": ledger,
        "evidence": evidence or {},
        "owner": "groundtruth",  # label ini milik kami, bukan field CoinGecko
    }


def compare(claim: dict, ledger: dict, mint: str, symbol: str = "") -> list[dict]:
    """Compare the aggregator's claim against the ledger and return findings.

    Only *disagreements* and *unknowns* produce findings. Agreement is not
    reported — a clean bill of health is the absence of findings, not a
    finding that says "everything is fine". The latter would be noise on every
    token and would train the reader to ignore the report.
    """
    out: list[dict] = []
    c_mint, l_mint = claim.get("mint_authority"), ledger.get("mint_authority")
    c_freeze, l_freeze = claim.get("freeze_authority"), ledger.get("freeze_authority")

    # --- unknown claim: the aggregator has no opinion ----------------------
    if c_mint is None:
        out.append(_finding(
            "audit.claim_missing_mint_authority", "low",
            "CoinGecko has no mint-authority claim for this token",
            "The index returned no usable mint_authority value, so its safety "
            "position on this token cannot be verified. The ledger still holds "
            "the fact; it is the index that is silent.",
            claim.get("source"), ledger.get("source"),
            {"claim_value": None, "ledger_value": l_mint},
        ))
    if c_freeze is None:
        out.append(_finding(
            "audit.claim_missing_freeze_authority", "low",
            "CoinGecko has no freeze-authority claim for this token",
            "No usable freeze_authority value in the index response. A freeze "
            "authority is the honeypot switch; silence on it is a gap, not a "
            "clean bill.",
            claim.get("source"), ledger.get("source"),
            {"claim_value": None, "ledger_value": l_freeze},
        ))

    # --- disagreement: the index is wrong (or the ledger moved) ------------
    if c_mint is not None and l_mint is not None and c_mint != l_mint:
        if l_mint:
            out.append(_finding(
                "audit.mint_authority_optimistic", "critical",
                "CoinGecko reports no mint authority while the ledger shows one live",
                "The index tells a reader the supply is fixed. The mint account "
                "says the deployer can still create tokens without limit. If a "
                "buyer sizes a position on the index's claim, they are exposed to "
                "dilution the index says cannot happen. Most likely a stale index "
                "— the authority was reinstated after it was last refreshed.",
                claim.get("source"), ledger.get("source"),
                {"claim": "no mint authority", "ledger": "mint authority live",
                 "authority_key": ledger.get("mint_authority_key")},
            ))
        else:
            out.append(_finding(
                "audit.mint_authority_pessimistic", "info",
                "CoinGecko reports a live mint authority but the ledger shows it revoked",
                "The index is more cautious than the chain. This is the safe "
                "direction to be wrong in, and it usually means the token was "
                "renounced after the index was last refreshed. Worth noting so a "
                "reader does not reject a token on a stale flag.",
                claim.get("source"), ledger.get("source"),
                {"claim": "mint authority live", "ledger": "revoked"},
            ))

    if c_freeze is not None and l_freeze is not None and c_freeze != l_freeze:
        if l_freeze:
            out.append(_finding(
                "audit.freeze_authority_optimistic", "critical",
                "CoinGecko reports no freeze authority while the ledger shows one live",
                "The index says holders cannot be frozen. The chain says they can. "
                "A buyer reading only the index would not know their account can be "
                "locked after purchase — the defining move of a honeypot.",
                claim.get("source"), ledger.get("source"),
                {"claim": "no freeze authority", "ledger": "freeze authority live",
                 "authority_key": ledger.get("freeze_authority_key")},
            ))
        else:
            out.append(_finding(
                "audit.freeze_authority_pessimistic", "info",
                "CoinGecko reports a live freeze authority but the ledger shows it revoked",
                "The index is more cautious than the chain; the hazard it warns "
                "about is no longer present on the ledger. Safe direction to be "
                "wrong in, but a reader relying on the index would overestimate risk.",
                claim.get("source"), ledger.get("source"),
                {"claim": "freeze authority live", "ledger": "revoked"},
            ))

    # --- holder-count drift ------------------------------------------------
    c_holders, l_holders = claim.get("holders_count"), None
    if c_holders is not None and claim.get("holders_last_updated"):
        out.append(_finding(
            "audit.holders_freshness", "info",
            f"Holder count is dated {claim['holders_last_updated']}",
            "Holder distribution in the index is refreshed on a schedule, not "
            "live. Between refreshes a token can gain or lose holders without the "
            "published count moving. Treat the number as a snapshot with a "
            "timestamp, not a current fact.",
            claim.get("source"), ledger.get("source"),
            {"holders_count": c_holders, "last_updated": claim["holders_last_updated"]},
        ))

    # --- the ledger itself admits it could not read ------------------------
    if ledger.get("parsed") is False:
        out.append(_finding(
            "audit.ledger_unreadable", "medium",
            "The mint account could not be parsed — the audit could not run",
            "Solana RPC returned an account that is not a parsable SPL mint. "
            "This may be a Token-2022 mint with an extension the parser does not "
            "understand, or a non-mint address. No authority comparison was "
            "possible, so nothing here is a clean bill.",
            claim.get("source"), ledger.get("source"),
            {"owner_program": ledger.get("owner_program")},
        ))

    # --- Token-2022: the part the aggregator does not cover -----------------
    # CoinGecko's mint_authority/freeze_authority pair is the whole story for a
    # legacy SPL mint. For Token-2022 it is not: transfer hooks, permanent
    # delegates and default-frozen accounts restrict holders without touching
    # either authority field. Every token in the live new_pools feed right now
    # is Token-2022, so this is not a corner case — it is most of the feed.
    ext = ledger.get("extensions") or {}
    for hz in (ext.get("hazards") or []):
        out.append(_finding(
            f"audit.token2022_{_snake(hz['extension'])}", "critical",
            f"Token-2022 {hz['extension']} can restrict holders after purchase",
            f"The mint carries the `{hz['extension']}` extension: {hz['hazard']}. "
            "This is invisible to an authority-only view — mint and freeze "
            "authority can both be revoked and the token still cannot be freely "
            "sold. CoinGecko's /info does not report Token-2022 extensions, so "
            "this finding comes from the ledger alone.",
            claim.get("source"), ledger.get("source"),
            {"extension": hz["extension"], "hazard": hz["hazard"], "state": hz.get("state")},
        ))

    if ext.get("unknown"):
        names = ", ".join(u["extension"] for u in ext["unknown"])
        out.append(_finding(
            "audit.token2022_unknown_extension", "medium",
            f"Token-2022 extension(s) not classified: {names}",
            "The mint carries extensions this audit does not recognise. They are "
            "not assumed benign — an unclassified extension is an open question, "
            "and its effect on transferability was not evaluated.",
            claim.get("source"), ledger.get("source"),
            {"extensions": ext["unknown"]},
        ))

    if ledger.get("owner_program") == "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb" \
            and not (ext.get("hazards") or ext.get("unknown")):
        present = ", ".join(ext.get("present") or []) or "none"
        out.append(_finding(
            "audit.token2022_extensions", "info",
            "Token-2022 mint — extensions inspected and found benign",
            f"The mint uses the Token-2022 program and carries only extensions "
            f"that do not restrict transfers ({present}). This differs from the "
            "earlier version of this audit, which disclaimed Token-2022 without "
            "reading it.",
            claim.get("source"), ledger.get("source"),
            {"owner_program": ledger.get("owner_program"), "extensions": ext.get("present")},
        ))

    for f in out:
        f["mint"] = mint
        f["symbol"] = symbol
    out.sort(key=lambda f: _SEV_ORDER.get(f["severity"], 9))
    return out


def comparable_pairs(claim: dict, ledger: dict) -> int:
    """How many authority fields can actually be compared right now.

    This is the number that decides whether a verdict is earned. A claim with
    both authority fields null and a ledger with both revoked shares *no*
    comparable field — there is nothing to agree about, and calling that
    'consistent' is the same error as calling a 401 consistent.
    """
    n = 0
    for key in ("mint_authority", "freeze_authority"):
        if claim.get(key) is not None and ledger.get(key) is not None:
            n += 1
    return n


def verdict_of(findings: list[dict], claim: dict | None = None,
               ledger: dict | None = None) -> tuple[str, str]:
    """Collapse findings into a headline verdict.

    The most important rule here: **a missing plane is not agreement.**

    If either source could not be read, the comparison did not happen, and the
    honest answer is 'inconclusive'. Returning 'consistent' in that case is the
    worst bug this codebase can have — it converts an outage into a clean bill
    of health, which is indistinguishable from a fabricated result.

    The same applies one level down: a source that answers but returns null for
    every comparable field has told us nothing. Two unknowns are not a match.
    So 'consistent' additionally requires at least one field to have been
    compared on both sides.

    'do not trade' requires a critical disagreement. Everything softer is
    'caution' or 'inconclusive'. Refusing to escalate a 'low' into a scare is
    part of being grounded; refusing to escalate a blindness into a pass is
    part of being honest.
    """
    claim_ok = bool(claim) and "unavailable" not in (claim.get("source") or "")
    ledger_ok = bool(ledger) and "unavailable" not in (ledger.get("source") or "")

    if not claim_ok and not ledger_ok:
        return ("inconclusive",
                "Neither source could be read — no comparison was possible.")
    if not claim_ok:
        return ("inconclusive",
                "The aggregator's claim could not be read, so there was nothing "
                "to compare the ledger against. This is a blindness, not a pass.")
    if not ledger_ok:
        return ("inconclusive",
                "The Solana ledger could not be read, so the aggregator's claim "
                "is unverified. This is a blindness, not a pass.")

    worst = min(findings, key=lambda f: _SEV_ORDER.get(f["severity"], 9)) if findings else None
    if worst and worst["severity"] == "critical":
        return "do not trade", worst["headline"]

    if comparable_pairs(claim, ledger) == 0:
        return ("inconclusive",
                "Both sources answered but neither carried a usable authority "
                "field, so they were never actually compared. Null is not a match.")

    if worst and worst["severity"] in ("high", "medium"):
        return "caution", worst["headline"]
    return "consistent", "No disagreement found; the open items are disclosure gaps."


def render_brief(reports: list[dict], mode: str = "live", scanned_at: str | None = None) -> str:
    """Telegram/Discord-ready brief. Plain text with a light markdown flavour.

    Every line that carries a number names the plane it came from, because the
    whole product is about knowing who claimed what.
    """
    scanned_at = scanned_at or datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%d %H:%M UTC"
    )
    disagree = [r for r in reports if r.get("verdict") == "do not trade"]
    caution = [r for r in reports if r.get("verdict") == "caution"]
    blind = [r for r in reports if r.get("verdict") == "inconclusive"]
    clean = [r for r in reports if r.get("verdict") == "consistent"]

    lines = [
        f"*groundtruth* — aggregator audit · {scanned_at}",
        f"_scanned {len(reports)} · source {mode}_",
        "",
    ]

    if disagree:
        lines.append(f"🔴 *{len(disagree)} do not trade* — index and ledger disagree:")
        for r in disagree[:6]:
            worst = (r.get("findings") or [{}])[0]
            lines.append(f"  • *{r.get('symbol') or r['mint'][:6]}* — {worst.get('rule', '?')}")
            lines.append(f"    {worst.get('headline', '')[:110]}")
        lines.append("")

    if caution:
        lines.append(f"🟠 *{len(caution)} caution* — open questions:")
        for r in caution[:6]:
            worst = (r.get("findings") or [{}])[0]
            lines.append(f"  • *{r.get('symbol') or r['mint'][:6]}* — {worst.get('headline', '')[:100]}")
        lines.append("")

    if blind:
        # This block must never be merged into the 'consistent' one. A token
        # that could not be compared has not passed anything.
        lines.append(f"⚪ *{len(blind)} inconclusive* — one plane was unreadable:")
        for r in blind[:6]:
            lines.append(f"  • *{r.get('symbol') or r['mint'][:6]}* — {r.get('verdict_reason', '')[:100]}")
        lines.append("")

    if clean:
        lines.append(f"🟢 *{len(clean)} consistent* — index and ledger agree:")
        for r in clean[:8]:
            lines.append(f"  ✅ *{r.get('symbol') or r['mint'][:6]}*")
        lines.append("")

    gaps = sum(len(r.get("findings") or []) for r in reports)
    if gaps:
        lines.append(f"_{gaps} finding(s) total. Full memo per token in the run output._")
    lines.append("")
    lines.append(f"_{ATTRIBUTION_TEXT} · {ATTRIBUTION_POWERED} · ledger via Solana RPC_")
    lines.append(f"_{LABEL_DISCLOSURE}_")
    return "\n".join(lines)


def render_memo(report: dict) -> str:
    """Long-form memo for one token, every claim paired with its ledger fact."""
    mint = report.get("mint", "")
    sym = report.get("symbol") or mint[:8]
    verdict = report.get("verdict", "?")
    claim = report.get("claim") or {}
    ledger = report.get("ledger") or {}

    mark = {"do not trade": "🔴", "caution": "🟠", "consistent": "🟢",
            "inconclusive": "⚪"}.get(verdict, "⚪")
    lines = [
        f"# {sym} — {mark} {verdict.upper()}",
        "",
        f"`{mint}`",
        "",
        f"_{report.get('verdict_reason', '')}_",
        "",
        "## What each plane says",
        "",
        "| fact | CoinGecko claim | Solana ledger |",
        "|---|---|---|",
        f"| mint authority | {_fmt_tri(claim.get('mint_authority'))} | {_fmt_tri(ledger.get('mint_authority'))} |",
        f"| freeze authority | {_fmt_tri(claim.get('freeze_authority'))} | {_fmt_tri(ledger.get('freeze_authority'))} |",
        f"| holders | {claim.get('holders_count') or '—'} | — (not counted here) |",
        f"| supply | — | {_fmt_num(ledger.get('supply_ui'))} |",
        "",
    ]

    findings = report.get("findings") or []
    if findings:
        lines.append("## Findings")
        lines.append("")
        for i, f in enumerate(findings, 1):
            lines.append(f"### {i}. [{f['severity'].upper()}] {f['headline']}")
            lines.append("")
            lines.append(f"*rule:* `{f['rule']}` · *owner:* groundtruth (not a CoinGecko field)")
            lines.append("")
            lines.append(f["detail"])
            lines.append("")
            if f.get("evidence"):
                lines.append("```json")
                lines.append(json.dumps(f["evidence"], indent=2))
                lines.append("```")
                lines.append("")
    else:
        lines.append("No disagreement found between the index and the ledger on the")
        lines.append("fields compared. That is not a safety endorsement — it means")
        lines.append("these two sources told the same story at scan time.")
        lines.append("")

    lines.append("## Reproduction")
    lines.append("")
    lines.append("- `GET /onchain/networks/solana/tokens/{mint}/info` — CoinGecko claim")
    lines.append("- `getAccountInfo(mint, jsonParsed)` — Solana ledger authority state")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append(f"_{ATTRIBUTION_TEXT} — [{ATTRIBUTION_LINK}]({ATTRIBUTION_LINK})_")
    lines.append(f"_{ATTRIBUTION_POWERED}. Ledger state read from Solana mainnet-beta._")
    lines.append(f"_{LABEL_DISCLOSURE}_")
    return "\n".join(lines)


def _fmt_tri(v) -> str:
    if v is None:
        return "unknown"
    return "live" if v else "revoked"


def _fmt_num(v) -> str:
    if v is None:
        return "—"
    try:
        return f"{float(v):,.0f}"
    except (TypeError, ValueError):
        return str(v)


def write_run(out_dir: str, reports: list[dict], mode: str) -> dict:
    """Persist a run: brief, per-token memos, machine-readable JSON, and a
    state file so consecutive runs can be diffed. This is what makes the agent
    autonomous rather than a one-shot command — the next run reads the state
    this one wrote."""
    os.makedirs(out_dir, exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    brief_txt = render_brief(reports, mode)
    with open(os.path.join(out_dir, "brief.md"), "w", encoding="utf-8") as fh:
        fh.write(brief_txt)

    payload = {"mode": mode, "scanned_at": stamp, "reports": reports}
    json_path = os.path.join(out_dir, f"audit-{stamp}.json")
    with open(json_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)

    with open(os.path.join(out_dir, "latest.json"), "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)

    blocked = [r for r in reports if r.get("verdict") == "do not trade"]
    return {
        "stamp": stamp,
        "brief": brief_txt,
        "json_path": json_path,
        "blocked": len(blocked),
        "total": len(reports),
    }
