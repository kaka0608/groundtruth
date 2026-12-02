"""Known-asset registry — an explicit, auditable fallback.

Why this file exists: the issuer classifier needs scale signals (supply,
liquidity, holder count) to tell a governed issuer apart from a rug switch. When
both data planes are rate-limited those signals are unavailable, and the honest
output is `issuer_class: unknown` — which then makes the report say "mint
authority live, do not trade" about USDC. That is a false positive produced by
missing data, not by the token.

So: a short curated list of canonical mints, used **only** when live scale data
is unavailable. It is deliberately tiny and hand-reviewed, and every use is
labelled in the report (`issuer_class_source: registry`) so a reader can see the
classification did not come from measurement.

This is not a safety allowlist. Being in this file changes the *interpretation*
of a live mint authority, never the underlying facts — supply, authorities and
holder count are always read from chain and always printed.
"""
from __future__ import annotations

# mint -> (symbol, display name, issuer description)
KNOWN: dict[str, tuple[str, str, str]] = {
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v": (
        "USDC", "USD Coin", "Circle — regulated stablecoin issuer"),
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB": (
        "USDT", "Tether USD (Solana)", "Tether — regulated stablecoin issuer"),
    "So11111111111111111111111111111111111111112": (
        "WSOL", "Wrapped SOL", "Solana native asset wrapper"),
    "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN": (
        "JUP", "Jupiter", "Jupiter Exchange governance token"),
    "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263": (
        "BONK", "Bonk", "community memecoin, authorities revoked at launch"),
    "mSoLzYCxHdYgdzU16g5QSh3i5K3z3KZK7ytfqcJm7So": (
        "mSOL", "Marinade staked SOL", "Marinade Finance liquid staking"),
    "7dHbWXmci3dT8UFYWYZweBLXgycu7Y3iL6trKn1Y7ARj": (
        "stSOL", "Lido staked SOL", "Lido liquid staking"),
}


def lookup(mint: str) -> tuple[str, str, str] | None:
    return KNOWN.get(mint)
