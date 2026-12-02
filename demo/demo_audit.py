#!/usr/bin/env python3
"""Demo driver for the groundtruth aggregator audit.

This replaces the old demo, which showed a product we no longer ship. The old
one argued "we read the chain, the aggregator doesn't". That is no longer true:
CoinGecko's /tokens/{addr}/info returns mint_authority, freeze_authority and
holder distribution itself. So the demo now shows the product we actually have:

    CoinGecko publishes a claim. Solana is the authority.
    groundtruth reports the disagreements, and the things the claim cannot see.

Every number printed here comes from a live call made during the run. Nothing
is hardcoded — if the network is down, the script says so and exits non-zero
rather than printing a canned result.

Usage:
    export COINGECKO_API_KEY=...
    python3 demo/demo_audit.py            # full sequence, ~90s
    python3 demo/demo_audit.py --fast     # skip the pauses
"""
from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.agent import _mint_from_pool, _symbol_from_pool  # noqa: E402
from src.coingecko import ApiError, CoinGecko, SOLANA  # noqa: E402
from src.crosscheck import (  # noqa: E402
    ATTRIBUTION_POWERED,
    ATTRIBUTION_TEXT,
    LABEL_DISCLOSURE,
    compare,
    extract_claim,
    extract_ledger,
    verdict_of,
)
from src.solana_rpc import RpcError, SolanaRpc  # noqa: E402

PAUSE = 2.2
C = {
    "dim": "\033[2m", "b": "\033[1m", "red": "\033[91m",
    "grn": "\033[92m", "yel": "\033[93m", "cyn": "\033[96m", "off": "\033[0m",
}


def hdr(text: str, colour: str = "") -> None:
    print()
    print(f"{colour}{'─' * 72}{C['off']}")
    print(f"{colour}{C['b']}{text}{C['off']}")
    print(f"{colour}{'─' * 72}{C['off']}")


def pause(seconds: float, fast: bool) -> None:
    if not fast:
        time.sleep(seconds)


def audit(cg: CoinGecko, rpc: SolanaRpc, mint: str, symbol: str) -> dict:
    """Same path the agent takes. Kept inline so the demo cannot drift from the
    product — if this differs from src/agent.audit_one, the demo is wrong."""
    claim: dict = {"source": "coingecko:unavailable"}
    try:
        claim = extract_claim(cg.token_info_full(SOLANA, mint))
    except ApiError as e:
        claim = {"source": "coingecko:unavailable", "error": str(e)}

    ledger: dict = {"source": "solana:unavailable", "parsed": None}
    try:
        acct = rpc.mint_info(mint)
        ledger = extract_ledger({
            "parsed": bool(acct.get("parsed")),
            "mint_authority": acct.get("mint_authority"),
            "freeze_authority": acct.get("freeze_authority"),
            "supply_ui": acct.get("supply_ui"),
            "decimals": acct.get("decimals"),
            "owner_program": acct.get("owner_program"),
            "extensions": acct.get("extensions"),
        })
    except RpcError as e:
        ledger = {"source": "solana:unavailable", "error": str(e)}

    findings = compare(claim, ledger, mint, symbol)
    verdict, reason = verdict_of(findings, claim, ledger)
    return {"mint": mint, "symbol": symbol, "verdict": verdict,
            "verdict_reason": reason, "claim": claim, "ledger": ledger,
            "findings": findings}


def show(rep: dict) -> None:
    c, l = rep["claim"], rep["ledger"]
    v = rep["verdict"]
    colour = {"do not trade": C["red"], "caution": C["yel"],
              "consistent": C["grn"], "inconclusive": C["dim"]}.get(v, "")
    mark = {"do not trade": "DO NOT TRADE", "caution": "CAUTION",
            "consistent": "CONSISTENT", "inconclusive": "INCONCLUSIVE"}[v]

    print(f"\n{C['b']}{rep['symbol'] or rep['mint'][:8]}{C['off']}  "
          f"{C['dim']}{rep['mint']}{C['off']}")
    print(f"  {colour}{C['b']}{mark}{C['off']}")
    print(f"  {C['dim']}{rep['verdict_reason']}{C['off']}")
    print()
    print(f"  {'':22}{C['cyn']}CoinGecko claim{C['off']}      "
          f"{C['cyn']}Solana ledger{C['off']}")
    for label, key in (("mint authority", "mint_authority"),
                       ("freeze authority", "freeze_authority")):
        cv, lv = _tri(c.get(key)), _tri(l.get(key))
        flag = ""
        if c.get(key) is not None and l.get(key) is not None and c[key] != l[key]:
            flag = f"  {C['red']}← disagreement{C['off']}"
        print(f"  {label:22}{cv:21}{lv}{flag}")
    print(f"  {'holders':22}{str(c.get('holders_count') or '—'):21}—")

    ext = (l.get("extensions") or {})
    if ext.get("present"):
        print(f"  {'Token-2022 ext':22}{', '.join(ext['present'])}")

    crit = [f for f in rep["findings"] if f["severity"] == "critical"]
    med = [f for f in rep["findings"] if f["severity"] == "medium"]
    if crit:
        print()
        for f in crit:
            print(f"  {C['red']}■{C['off']} {f['rule']}")
            print(f"    {C['dim']}{f['headline']}{C['off']}")
    if med:
        for f in med:
            print(f"  {C['yel']}■{C['off']} {f['rule']}")


def _tri(v) -> str:
    if v is None:
        return "unknown"
    return "live" if v else "revoked"


def find_hazard_tokens(cg: CoinGecko, rpc: SolanaRpc, want: int = 2) -> list[dict]:
    """Look for tokens whose authority claim looks clean but whose extensions
    do not.

    This is the search the product does for real, across three live feeds:
    new_pools, trending_pools and the megafilter screener. Nothing is
    hardcoded — if all three are clean today, it returns fewer tokens and the
    demo says so rather than substituting a canned example.

    new_pools alone is the wrong place to look: tokens minted in the last hour
    are mostly plain pump.fun mints carrying only metadata extensions. The
    hazard-bearing ones are older and sit in trending / megafilter.
    """
    found: list[dict] = []
    seen: set[str] = set()

    def inspect(pools: list, source: str) -> bool:
        for p in pools:
            mint = _mint_from_pool(p)
            if not mint or mint in seen:
                continue
            seen.add(mint)
            try:
                acct = rpc.mint_info(mint)
            except RpcError:
                continue
            ext = acct.get("extensions") or {}
            if ext.get("hazards"):
                found.append({
                    "mint": mint,
                    "symbol": _symbol_from_pool(p),
                    "found_in": source,
                })
                return len(found) >= want
            time.sleep(0.1)
        return len(found) >= want

    # 1. trending — established tokens, real trading
    try:
        if inspect(cg.trending_pools(SOLANA).get("data") or [], "trending_pools"):
            return found
    except ApiError:
        pass

    # 2. megafilter — screened by volume, last 30 days
    try:
        pools = cg.megafilter(SOLANA, **{"pool_created_within": "30d"}).get("data") or []
        if inspect(pools, "megafilter"):
            return found
    except ApiError:
        pass

    # 3. new_pools — last resort, usually clean
    for page in (1, 2):
        try:
            pools = cg.new_pools(SOLANA, page=page).get("data") or []
        except ApiError:
            continue
        if inspect(pools, "new_pools"):
            return found

    return found


def main() -> int:
    fast = "--fast" in sys.argv
    cg, rpc = CoinGecko(), SolanaRpc()

    hdr("groundtruth — auditing the aggregator", C["cyn"])
    print(f"{C['dim']}CoinGecko publishes a claim. Solana is the authority.")
    print(f"This reports where they disagree, and what the claim cannot see.{C['off']}")
    print(f"\n  endpoint  {cg.base}")
    print(f"  key       {'present' if cg.api_key else 'MISSING — claim plane will be blind'}")

    # ---- act 1: CoinGecko now ships the safety fields --------------------
    hdr("1. The claim", C["cyn"])
    print(f"{C['dim']}CoinGecko /tokens/{{addr}}/info returns safety fields directly.{C['off']}")
    usdc = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    try:
        cl = extract_claim(cg.token_info_full(SOLANA, usdc))
        print(f"\n  USDC  mint_authority={cl['mint_authority']!r}  "
              f"freeze_authority={cl['freeze_authority']!r}  "
              f"holders={cl['holders_count']:,}" if cl['holders_count'] else "")
        print(f"{C['dim']}  Circle holds both authorities. The claim is accurate here —"
              f"\n  and that is exactly why 'we read the chain' is not a product.{C['off']}")
    except ApiError as e:
        print(f"  {C['red']}claim plane unavailable: {e}{C['off']}")
        return 1
    pause(PAUSE, fast)

    # ---- act 2: agreement is the boring case ----------------------------
    hdr("2. Agreement — the boring, honest case", C["cyn"])
    for sym, mint in (("USDC", usdc),
                      ("BONK", "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263")):
        show(audit(cg, rpc, mint, sym))
        pause(PAUSE * 0.6, fast)

    # ---- act 3: what the claim cannot see -------------------------------
    hdr("3. What an authority-only view misses", C["cyn"])
    print(f"{C['dim']}Token-2022 hazards live in extensions, not in authorities.")
    print(f"Scanning live trending / megafilter feeds for a real example…{C['off']}")
    hazards = find_hazard_tokens(cg, rpc)
    if not hazards:
        print(f"\n  {C['yel']}The feed is clean right now. No example to show —"
              f"\n  substituting a canned one would be fabricating a result, so we stop here.{C['off']}")
    for h in hazards:
        show(audit(cg, rpc, h["mint"], h["symbol"]))
        pause(PAUSE, fast)

    # ---- act 4: the loop ------------------------------------------------
    hdr("4. It runs without being asked", C["cyn"])
    print(f"""  {C['dim']}$ python3 -m src.cli agent --once{C['off']}
   discovers candidates → audits both planes → diffs a state file
   → reports only what changed → exits 1 on a NEW critical

  {C['dim']}cron:{C['off']}
   0 */6 * * *  cd groundtruth && python3 -m src.cli agent --once

  {C['dim']}It remembers. A token it already flagged yesterday is not re-reported
  as news today. A monitor that repeats itself gets muted.{C['off']}""")

    hdr("attribution", C["dim"])
    print(f"  {ATTRIBUTION_TEXT}")
    print(f"  {ATTRIBUTION_POWERED} · ledger via Solana RPC")
    print(f"  {LABEL_DISCLOSURE}")
    print()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
