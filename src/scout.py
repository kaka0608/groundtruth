"""Scout — candidate discovery + full audit.

The discovery step is deliberately cheap and the audit step is deliberately
expensive, because they fail differently. Discovery can be wrong (a token is
illiquid and boring); audit must be correct (it prints a verdict a reader might
act on).

When no API key is configured, discovery falls back to a curated seed list so the
demo still runs end to end. It never pretends a seed list is live discovery —
`mode` says which path produced the candidates.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass

from . import known_assets
from .coingecko import ApiError, CoinGecko, SOLANA
from .risk import audit
from .solana_rpc import RpcError, SolanaRpc

# Tokens seeded for offline/rate-limited demos. A mix on purpose: one with
# revoked authorities (USDC), one wrapped native (WSOL), one liquid memecoin.
# The value of the seed set is that the rules produce *different* verdicts on
# them — a demo where everything is green proves nothing.
SEED = [
    ("EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v", "USDC"),
    ("So11111111111111111111111111111111111111112", "WSOL"),
    ("DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263", "BONK"),
    ("JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN", "JUP"),
]


@dataclass
class Candidate:
    mint: str
    symbol: str = ""
    source: str = "seed"
    raw: dict | None = None


def discover(cg: CoinGecko, limit: int = 10) -> tuple[list[Candidate], str]:
    """Return (candidates, mode). Mode is 'live' or 'seed' and is reported to the
    reader — a scout that hides its own fallback is lying by omission."""
    try:
        data = cg.new_pools(SOLANA, page=1)
        pools = data.get("data") or []
        out, seen = [], set()
        for p in pools:
            attrs = p.get("attributes") or {}
            # Response shape (2026-12): the mint lives in relationships.base_token,
            # the pool address in attributes.address. Older payloads put a
            # base_token object inside attributes; support both.
            mint = None
            rel = (p.get("relationships") or {}).get("base_token") or {}
            mint = ((rel.get("data") or {}) or {}).get("id")
            if mint and "_" in mint:  # "solana_<mint>" → strip network prefix
                mint = mint.split("_", 1)[1]
            if not mint:
                base = attrs.get("base_token") or {}
                mint = base.get("address")
            if not mint or mint in seen:
                continue
            seen.add(mint)
            sym = (attrs.get("base_token_symbol")
                   or ((attrs.get("base_token") or {}) or {}).get("symbol") or "")
            if not sym:
                # pool name is "<base> / <quote>" — take the base side as a label
                nm = attrs.get("name") or ""
                if " / " in nm:
                    sym = nm.split(" / ")[0].strip()
            out.append(Candidate(mint=mint, symbol=sym,
                                 source="coingecko.new_pools", raw=attrs))
            if len(out) >= limit:
                break
        if out:
            return out, "live:new_pools"
    except ApiError as e:
        if e.status not in (401, 429):
            raise
        # 401 -> key required for this endpoint; 429 -> public tier exhausted.
        # Both are expected without an Analyst key; fall through to the seed set.

    return [Candidate(mint=m, symbol=s) for m, s in SEED], "seed:fallback"


def market_snapshot(cg: CoinGecko, mint: str) -> dict:
    """Pull the market-plane view for one token, degrading gracefully.

    CoinGecko is the only source for liquidity, so when it is unavailable the
    field is explicitly unknown rather than zero — those mean different things
    and the risk engine treats them differently.
    """
    snap: dict = {"liquidity_usd": None, "price_usd": None, "fdv_usd": None,
                  "pool_name": None, "reproduce": "", "liquidity_error": None}

    try:
        info = cg.token_info(SOLANA, mint)
        attrs = (info.get("data") or {}).get("attributes") or {}
        snap["price_usd"] = float(attrs.get("price_usd") or 0) or None
        snap["fdv_usd"] = float(attrs.get("fdv_usd") or 0) or None
        reserve = attrs.get("total_reserve_in_usd")
        snap["liquidity_usd"] = float(reserve) if reserve else None
        snap["name"] = attrs.get("name")
        snap["symbol"] = attrs.get("symbol")
        snap["reproduce"] = (
            f"curl -s 'https://api.coingecko.com/api/v3/onchain/networks/solana/tokens/{mint}'"
        )
    except ApiError as e:
        snap["liquidity_error"] = f"token_info: HTTP {e.status}"

    if not snap.get("liquidity_usd"):
        try:
            pools = cg.token_pools(SOLANA, mint)
            plist = pools.get("data") or []
            best, best_res = None, 0.0
            for p in plist:
                a = p.get("attributes") or {}
                res = float(a.get("reserve_in_usd") or 0)
                if res > best_res:
                    best, best_res = a, res
            if best:
                snap["liquidity_usd"] = best_res or None
                snap["pool_name"] = best.get("name")
                snap["reproduce"] = (
                    f"curl -s 'https://api.coingecko.com/api/v3/onchain/networks/solana/tokens/{mint}/pools'"
                )
        except ApiError as e:
            snap["liquidity_error"] = f"token_pools: HTTP {e.status}"

    if snap.get("liquidity_usd") is None:
        snap["reproduce"] += "  # liquidity unavailable — reported as unknown, not zero"

    return snap


def audit_token(cg: CoinGecko, rpc: SolanaRpc, mint: str, symbol: str = "") -> dict:
    """Full audit: both planes, then the verdict."""
    market = market_snapshot(cg, mint)

    try:
        chain = rpc.mint_info(mint)
    except RpcError as e:
        chain = {"exists": False, "rpc_error": str(e)}

    holders = {"count": 0, "accounts": []}
    if chain.get("exists"):
        try:
            holders = rpc.largest_accounts(mint)
        except RpcError:
            pass

    verdict = audit(
        mint=mint,
        market=market,
        chain=chain,
        holders=holders,
        symbol=symbol or market.get("symbol") or (known_assets.lookup(mint) or ("", "", ""))[0],
        name=market.get("name") or (known_assets.lookup(mint) or ("", "", ""))[1],
    )

    out = verdict.to_dict()
    out["worst"] = verdict.worst()
    out["counts"] = verdict.counts()
    out["blocked"] = verdict.blocked()
    out["findings"] = [f.to_dict() for f in verdict.sorted_findings()]
    return out
