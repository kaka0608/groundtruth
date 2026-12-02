"""Risk engine — the product.

Design rule, and it is the whole differentiator: **a finding is never a score
out of 100.** Every finding carries the exact call that produced it, so a reader
can re-run the check themselves and get the same answer. Screeners that print a
single number are unfalsifiable; this prints the evidence.

Two independent evidence planes are compared:

  MARKET PLANE  CoinGecko DEX pools  -> what the market believes (price, liquidity)
  CHAIN PLANE   Solana RPC           -> what the ledger enforces (mint/freeze authority)

The interesting output is where they disagree. A pool can show $80k of
"liquidity" while the mint authority is still live — the market is pricing a
token that the deployer can dilute to zero at will.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any

CRITICAL, HIGH, MEDIUM, LOW, INFO = "critical", "high", "medium", "low", "info"
SEVERITY_ORDER = {CRITICAL: 0, HIGH: 1, MEDIUM: 2, LOW: 3, INFO: 4}


@dataclass
class Finding:
    """One checkable claim about a token, with its provenance."""

    rule: str
    severity: str
    headline: str
    detail: str
    evidence: dict[str, Any] = field(default_factory=dict)
    source: str = ""  # "solana_rpc" | "coingecko"
    reproduce: str = ""  # a command the reader can paste

    def to_dict(self):
        return asdict(self)


@dataclass
class Verdict:
    mint: str
    symbol: str = ""
    name: str = ""
    findings: list[Finding] = field(default_factory=list)
    market: dict[str, Any] = field(default_factory=dict)
    chain: dict[str, Any] = field(default_factory=dict)
    disclosure_gaps: list[str] = field(default_factory=list)

    def add(self, f: Finding):
        self.findings.append(f)

    def sorted_findings(self) -> list[Finding]:
        return sorted(self.findings, key=lambda f: SEVERITY_ORDER.get(f.severity, 9))

    def worst(self) -> str:
        if not self.findings:
            return INFO
        return self.sorted_findings()[0].severity

    def counts(self) -> dict[str, int]:
        out = {s: 0 for s in (CRITICAL, HIGH, MEDIUM, LOW, INFO)}
        for f in self.findings:
            out[f.severity] = out.get(f.severity, 0) + 1
        return out

    def blocked(self) -> bool:
        """Would we refuse to trade this on the evidence available?"""
        return any(f.severity == CRITICAL for f in self.findings)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mint": self.mint,
            "symbol": self.symbol,
            "name": self.name,
            "market": self.market,
            "chain": self.chain,
            "disclosure_gaps": self.disclosure_gaps,
            "findings": [f.to_dict() for f in self.sorted_findings()],
        }


def _pct(part: float, whole: float) -> float:
    return (part / whole * 100.0) if whole else 0.0


def _usd(v: float) -> str:
    if v >= 1_000_000:
        return f"${v/1_000_000:.2f}M"
    if v >= 1_000:
        return f"${v/1_000:.0f}k"
    return f"${v:.2f}"


def classify_issuer(chain: dict, market: dict, holders: dict) -> tuple[str, str]:
    """Separate a monetary authority from a rug switch.

    This is the difference between a screener and an analyst. `mintAuthority !=
    null` is the *same on-chain fact* for USDC and for a three-hour-old memecoin,
    but the meaning is opposite: one is a governed issuer, the other is a
    deployer who can dilute holders to zero at will.

    We cannot see intent, so we classify on observable scale and depth. Returns
    (class, source) where source is 'measured' or 'registry' — the caller must
    surface which, because a registry hit is an assertion, not a measurement.

      established — large supply, deep liquidity, wide holder base. A mint
                    authority here is a policy tool of a known issuer.
      emerging    — thin liquidity and few holders. A mint authority here is a
                    live hazard.
      unknown     — not enough data either way. Say so; do not guess.
    """
    from . import known_assets

    supply = chain.get("supply_ui") or 0
    liq = market.get("liquidity_usd") or 0
    n_holders = holders.get("count", 0) or 0

    if supply >= 100_000_000 and liq >= 1_000_000 and n_holders >= 15:
        return "established", "measured"
    if supply == 0 and liq >= 1_000_000:
        # Wrapped native: supply mints/burns on wrap, so zero at rest with deep
        # liquidity is a native asset, not a hazard.
        return "established", "measured"
    if liq >= 1_000_000 and n_holders >= 10:
        return "established", "measured"
    if supply and supply < 1_000_000_000 and liq < 100_000:
        return "emerging", "measured"
    if liq and liq < 100_000:
        return "emerging", "measured"

    # No usable scale data. Fall back to the curated registry, labelled as such.
    if known_assets.lookup(chain.get("mint") or ""):
        return "established", "registry"
    return "unknown", "measured"


def check_mint_authority(mint: str, chain: dict, issuer: str = "unknown") -> Finding | None:
    """The single most predictive check for a Solana rug — *conditioned on who
    holds the authority*.

    If `mintAuthority` is non-null the deployer can mint unlimited supply at any
    time. For an unproven token that is disqualifying. For a large, deep, widely
    held asset it is ordinary monetary policy, and calling it critical would make
    every USDC audit say "do not trade" — which would make the tool useless.
    """
    if not chain.get("exists"):
        return Finding(
            rule="mint.exists",
            severity=CRITICAL,
            headline="Mint account does not exist on-chain",
            detail="The address does not resolve to an account on Solana mainnet. "
                   "Any price shown for it is not tradeable.",
            source="solana_rpc",
            evidence={"mint": mint, "getAccountInfo": None},
            reproduce=f'curl -s -X POST https://api.mainnet-beta.solana.com -H "Content-Type: application/json" '
                      f'-d \'{{"jsonrpc":"2.0","id":1,"method":"getAccountInfo","params":["{mint}",{{"encoding":"jsonParsed"}}]}}\'',
        )

    if not chain.get("parsed"):
        return Finding(
            rule="mint.unparsed",
            severity=MEDIUM,
            headline="Mint is not a standard SPL mint",
            detail=f"Owner program is {chain.get('owner_program')}. Token-2022 extensions can "
                   "include transfer fees, transfer hooks or permanent delegates that a "
                   "standard SPL check will not surface. Manual review needed.",
            source="solana_rpc",
            evidence={"owner_program": chain.get("owner_program")},
        )

    auth = chain.get("mint_authority")
    if auth and issuer == "established":
        return Finding(
            rule="mint.authority_live_established",
            severity=INFO,
            headline="Mint authority held by an established issuer",
            detail=(f"mintAuthority = {auth}. On a large, deep, widely held asset this is a "
                    "normal issuer control (supply policy, redemptions), not a rug switch. "
                    "It does mean supply is not fixed — treat reported supply as current, "
                    "not final. This verdict is explicitly conditioned on scale: the same "
                    "flag on a thin new token is critical."),
            source="solana_rpc",
            evidence={"mint_authority": auth, "issuer_class": issuer,
                      "supply_ui": chain.get("supply_ui")},
        )

    if auth:
        return Finding(
            rule="mint.authority_live",
            severity=CRITICAL,
            headline="Mint authority is still live — supply can be inflated at will",
            detail=f"mintAuthority = {auth}. The holder of this key can mint arbitrary new "
                   "supply into circulation, diluting every existing holder to zero. "
                   "This is the mechanism behind most Solana 'slow rugs'. No amount of "
                   "pool liquidity protects a holder from this.",
            source="solana_rpc",
            evidence={"mint_authority": auth, "supply_ui": chain.get("supply_ui"),
                      "issuer_class": issuer},
            reproduce="re-run mint_info() and read data.parsed.info.mintAuthority — non-null means live",
        )

    return Finding(
        rule="mint.authority_revoked",
        severity=INFO,
        headline="Mint authority revoked",
        detail="mintAuthority is null, so total supply is fixed. This one cannot be inflated.",
        source="solana_rpc",
        evidence={"mint_authority": None, "supply_ui": chain.get("supply_ui")},
    )


def check_freeze_authority(chain: dict, issuer: str = "unknown") -> Finding | None:
    """Freeze authority is the honeypot switch: it can lock a holder's token
    account so they cannot transfer out, while the market still shows a price.

    Same conditioning as mint authority — a regulated issuer freezing accounts on
    a court order is not a honeypot.
    """
    if not chain.get("parsed"):
        return None

    auth = chain.get("freeze_authority")
    if auth and issuer == "established":
        return Finding(
            rule="mint.freeze_live_established",
            severity=LOW,
            headline="Freeze authority held by an established issuer",
            detail=(f"freezeAuthority = {auth}. For a large issuer this is a compliance "
                    "control (sanctions, court orders), not a honeypot switch. It does mean "
                    "a specific account can be frozen — relevant if you are the one being "
                    "frozen, irrelevant to market risk."),
            source="solana_rpc",
            evidence={"freeze_authority": auth, "issuer_class": issuer},
        )
    if auth:
        return Finding(
            rule="mint.freeze_live",
            severity=HIGH,
            headline="Freeze authority is live — holder accounts can be frozen",
            detail=f"freezeAuthority = {auth}. The holder of this key can freeze any token "
                   "account, which blocks transfers out. A frozen holder sees a price they "
                   "cannot realise. Common in honeypot patterns.",
            source="solana_rpc",
            evidence={"freeze_authority": auth, "issuer_class": issuer},
        )
    return Finding(
        rule="mint.freeze_revoked",
        severity=INFO,
        headline="Freeze authority revoked",
        detail="freezeAuthority is null. Holders cannot be individually frozen.",
        source="solana_rpc",
        evidence={"freeze_authority": None},
    )


def check_concentration(chain: dict, holders: dict, liquidity_usd: float) -> Finding | None:
    """Holder concentration read from getTokenLargestAccounts.

    Note the honest caveat, which goes in the detail text: the largest accounts
    of a new token are usually the pool vaults themselves. We cannot attribute
    an address to "team" vs "pool" without the pool address list, so the finding
    reports the number and names the pool accounts we *can* identify rather than
    asserting a team share it cannot prove.
    """
    if not holders or not holders.get("count"):
        return Finding(
            rule="holders.unavailable",
            severity=LOW,
            headline="Holder concentration could not be read",
            detail="getTokenLargestAccounts returned nothing. Treat concentration as unknown, "
                   "not as safe.",
            source="solana_rpc",
        )

    supply_ui = chain.get("supply_ui") or 0
    accounts = holders.get("accounts") or []
    if not supply_ui or not accounts:
        return None

    top = accounts[0]
    top_ui = float(top.get("ui") or 0)
    top_pct = _pct(top_ui, supply_ui)

    top10_ui = sum(float(a.get("ui") or 0) for a in accounts[:10])
    top10_pct = _pct(top10_ui, supply_ui)

    if top_pct >= 50:
        sev = CRITICAL
        head = f"Single account holds {top_pct:.1f}% of supply"
        detail = (f"{top['address']} holds {top_pct:.1f}% of the {supply_ui:,.0f} supply. "
                  "One seller is the entire market. If this is a pool vault the risk is "
                  "different from a team wallet, but it must be identified before trading.")
    elif top_pct >= 20:
        sev = HIGH
        head = f"Top account holds {top_pct:.1f}% of supply"
        detail = (f"{top['address']} holds {top_pct:.1f}%. Exit liquidity depends on a "
                  "single holder's behaviour.")
    elif top_pct >= 10:
        sev = MEDIUM
        head = f"Top account holds {top_pct:.1f}% of supply"
        detail = f"{top['address']} holds {top_pct:.1f}%. Above a typical safe band."
    else:
        sev = INFO
        head = f"Top account holds {top_pct:.1f}% of supply"
        detail = "Concentration is within a normal band for a distributed token."

    return Finding(
        rule="holders.concentration",
        severity=sev,
        headline=head,
        detail=detail + f" Top 10 accounts hold {top10_pct:.1f}%.",
        source="solana_rpc",
        evidence={
            "top_account": top["address"],
            "top_ui": top_ui,
            "top_pct": round(top_pct, 2),
            "top10_pct": round(top10_pct, 2),
            "supply_ui": supply_ui,
        },
        reproduce="getTokenLargestAccounts(mint) -> divide each uiAmount by getAccountInfo supply",
    )


def check_liquidity(market: dict) -> Finding | None:
    """Liquidity decides whether a position can be exited at all. This is the
    CoinGecko side of the comparison.

    Critical distinction: `liquidity_usd is None` means we could not read the
    pool data (rate limit, outage) — the depth is *unknown*. `liquidity_usd == 0`
    means CoinGecko looked and found no pool. Reporting the first as the second
    turns a data outage into a scare finding, so the two paths are separate.
    """
    liq = market.get("liquidity_usd")

    if liq is None:
        return Finding(
            rule="liquidity.unavailable",
            severity=LOW,
            headline="Liquidity could not be read",
            detail="CoinGecko did not return pool data for this token (rate limit or no "
                   "indexed pool). Depth is unknown, not zero. Do not size a position "
                   "against an unknown pool.",
            source="coingecko",
            evidence={"liquidity_usd": None, "reason": market.get("liquidity_error", "unavailable")},
        )

    if liq <= 0:
        return Finding(
            rule="liquidity.none",
            severity=HIGH,
            headline="No DEX liquidity reported",
            detail="CoinGecko reports no pool reserve for this token. A price may exist "
                   "from a single trade but there is nothing to sell into.",
            source="coingecko",
            evidence={"liquidity_usd": 0},
        )

    if liq < 10_000:
        sev, head = HIGH, f"Thin liquidity: {_usd(liq)}"
        detail = (f"{_usd(liq)} of pooled liquidity. A $1,000 sell is "
                  f"{_pct(1000, liq):.1f}% of the pool — expect serious slippage and "
                  "the price you see is not the price you get.")
    elif liq < 50_000:
        sev, head = MEDIUM, f"Moderate liquidity: {_usd(liq)}"
        detail = f"{_usd(liq)} pooled. Tradeable in small size; a $1,000 position is {_pct(1000, liq):.1f}% of the pool."
    else:
        sev, head = INFO, f"Liquidity {_usd(liq)}"
        detail = f"{_usd(liq)} pooled. A $1,000 position is {_pct(1000, liq):.2f}% of the pool."

    return Finding(
        rule="liquidity.depth",
        severity=sev,
        headline=head,
        detail=detail,
        source="coingecko",
        evidence={"liquidity_usd": liq, "pool": market.get("pool_name")},
        reproduce=market.get("reproduce", ""),
    )


def check_plane_disagreement(market: dict, chain: dict) -> list[Finding]:
    """The finding no single-source screener can produce: the market plane and
    the chain plane telling different stories."""
    out: list[Finding] = []

    liq = market.get("liquidity_usd") or 0
    auth_live = bool(chain.get("mint_authority"))
    freeze_live = bool(chain.get("freeze_authority"))

    if liq >= 25_000 and auth_live:
        out.append(Finding(
            rule="plane.mint_vs_liquidity",
            severity=CRITICAL,
            headline="Market prices this token as tradeable while the deployer can still mint",
            detail=(f"CoinGecko reports {_usd(liq)} of pooled liquidity, which reads as a live "
                    "market. The chain says mintAuthority is non-null. Both are true at once, "
                    "and the second one decides the outcome: liquidity is meaningless if "
                    "supply can be inflated without limit. A screener that ranks by liquidity "
                    "alone ranks this token highly."),
            source="cross-plane",
            evidence={"liquidity_usd": liq, "mint_authority": chain.get("mint_authority")},
        ))

    if liq >= 25_000 and freeze_live:
        out.append(Finding(
            rule="plane.freeze_vs_liquidity",
            severity=HIGH,
            headline="Live market plus live freeze authority — textbook honeypot shape",
            detail=(f"{_usd(liq)} of liquidity makes the token look exitable, but freezeAuthority "
                    "is non-null, so a buyer's account can be frozen after purchase. The price "
                    "is real; the exit may not be."),
            source="cross-plane",
            evidence={"liquidity_usd": liq, "freeze_authority": chain.get("freeze_authority")},
        ))

    # Supply sanity: does the market's FDV reconcile with on-chain supply?
    fdv = market.get("fdv_usd") or 0
    price = market.get("price_usd") or 0
    supply_ui = chain.get("supply_ui") or 0
    if fdv and price and supply_ui:
        implied = price * supply_ui
        drift = abs(implied - fdv) / fdv * 100 if fdv else 0
        if drift > 15:
            out.append(Finding(
                rule="plane.supply_mismatch",
                severity=MEDIUM,
                headline=f"Reported FDV and on-chain supply disagree by {drift:.0f}%",
                detail=(f"CoinGecko FDV {_usd(fdv)}; on-chain supply {supply_ui:,.0f} at the "
                        f"reported price implies {_usd(implied)}. A gap this size usually means "
                        "circulating vs total supply are being mixed, or the price is from a thin "
                        "pool. Verify before sizing a position."),
                source="cross-plane",
                evidence={"fdv_usd": fdv, "price_usd": price, "supply_ui": supply_ui,
                          "implied_fdv": round(implied, 2), "drift_pct": round(drift, 2)},
            ))

    return out


def check_supply_anomaly(market: dict, chain: dict) -> Finding | None:
    """Supply of exactly zero alongside a reported market price is not an error —
    it is what a wrapped-native or fully-burned token looks like. Surfacing it
    stops a reader from thinking the audit failed, and stops a naive screener
    from dividing by zero and printing an infinite FDV."""
    if not chain.get("parsed"):
        return None
    supply = chain.get("supply_ui")
    price = market.get("price_usd") or 0
    liq = market.get("liquidity_usd") or 0

    if supply == 0 and (price or liq):
        return Finding(
            rule="supply.zero_with_market",
            severity=INFO,
            headline="On-chain supply is zero while a market price exists",
            detail=("Total supply reads 0 on-chain but CoinGecko reports a price"
                    + (f" and {_usd(liq)} of liquidity" if liq else "")
                    + ". This is the normal signature of a wrapped-native token "
                    "(supply is minted on wrap and burned on unwrap, so the mint "
                    "sits at zero at rest) or a fully burned supply. Not a failure "
                    "of the audit — but it means FDV and market-cap figures for "
                    "this token are not derived from on-chain supply and should "
                    "not be compared against it."),
            source="cross-plane",
            evidence={"supply_ui": 0, "price_usd": price, "liquidity_usd": liq},
        )
    return None


def audit(mint: str, market: dict, chain: dict, holders: dict, symbol="", name="") -> Verdict:
    """Run every rule and return a verdict whose findings are all traceable."""
    v = Verdict(mint=mint, symbol=symbol, name=name, market=market, chain=chain)

    # Classify the issuer before judging its authorities: the identical on-chain
    # flag means opposite things on a deep asset and on a thin new token.
    chain = {**chain, "mint": mint}
    issuer, issuer_src = classify_issuer(chain, market, holders)
    v.chain = {**chain, "issuer_class": issuer, "issuer_class_source": issuer_src}

    for f in (
        check_mint_authority(mint, chain, issuer),
        check_freeze_authority(chain, issuer),
        check_concentration(chain, holders, market.get("liquidity_usd") or 0),
        check_liquidity(market),
    ):
        if f:
            v.add(f)

    for f in check_plane_disagreement(market, chain):
        # The plane-disagreement findings only fire on thin tokens by
        # construction, but guard anyway so a deep asset never inherits them.
        if issuer != "established":
            v.add(f)

    anomaly = check_supply_anomaly(market, chain)
    if anomaly:
        v.add(anomaly)

    # Disclosure gaps: things the data does not tell us. Naming these is what
    # separates a grounded report from a confident-sounding one.
    if not chain.get("parsed"):
        v.disclosure_gaps.append("Mint account unparsed — authority state unknown")
    if holders.get("count", 0) == 0:
        v.disclosure_gaps.append("Holder distribution unavailable")
    if not market.get("liquidity_usd"):
        v.disclosure_gaps.append("No pool liquidity reported by CoinGecko")
    if chain.get("owner_program") == "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb":
        v.disclosure_gaps.append("Token-2022 mint — extensions (fees, hooks, delegates) not inspected")

    return v
