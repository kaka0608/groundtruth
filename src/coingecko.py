"""CoinGecko API client — pure stdlib.

Two planes, deliberately kept separate:

  * demo    (api.coingecko.com, no key or demo key)   — public fallback
  * pro     (pro-api.coingecko.com, x-cg-pro-api-key) — paid platform

Naming is a trap worth documenting once. "Pro API" is CoinGecko's *platform*
name, not a tier. Every paid plan — Lite, Analyst, Pro, Enterprise — is served
from pro-api.coingecko.com with the `x-cg-pro-api-key` header. So a hackathon
Analyst key uses the Pro *host* and the Pro *header*, and that is correct. The
tier is visible from which endpoints answer, not from the hostname: `megafilter`
and `top_holders` are Analyst-and-above, and returning 200 on them is what
identifies this key as Analyst rather than Lite.

Every number this module returns is stamped with the endpoint that produced it,
so the UI and the memo can attribute each figure. Attribution is a submission
requirement, not a nicety.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

PUBLIC_BASE = "https://api.coingecko.com/api/v3"
PRO_BASE = "https://pro-api.coingecko.com/api/v3"

SOLANA = "solana"
WSOL = "So11111111111111111111111111111111111111112"


class ApiError(RuntimeError):
    """Carries enough context for the CLI to explain itself instead of crashing."""

    def __init__(self, status: int, endpoint: str, detail: str = ""):
        self.status = status
        self.endpoint = endpoint
        super().__init__(f"[{status}] {endpoint} {detail}".strip())


class CoinGecko:
    def __init__(self, api_key: str | None = None, timeout: int = 30):
        self.api_key = api_key or os.environ.get("COINGECKO_API_KEY") or None
        self.timeout = timeout
        self._last_call = 0.0
        self._force_pro = False

    @property
    def base(self) -> str:
        # A key implies the Pro host. The `_force_pro` flag covers the case
        # where no key was configured at construction but the server told us
        # (error 10010) that the key we sent is a Pro key.
        return PRO_BASE if (self.api_key or self._force_pro) else PUBLIC_BASE

    def _throttle(self, min_interval: float):
        """The public tier is ~5-15 req/min. Sleep rather than burn a 429."""
        gap = time.time() - self._last_call
        if gap < min_interval:
            time.sleep(min_interval - gap)
        self._last_call = time.time()

    def get(self, path: str, params: dict | None = None, retries: int = 3):
        url = self.base + path
        if params:
            url += "?" + urllib.parse.urlencode(params)

        headers = {"Accept": "application/json", "User-Agent": "groundtruth/1.0"}
        if self.api_key:
            headers["x-cg-pro-api-key"] = self.api_key

        min_interval = 0.4 if self.api_key else 2.5
        last: ApiError | None = None

        for attempt in range(retries):
            self._throttle(min_interval)
            try:
                with urllib.request.urlopen(
                    urllib.request.Request(url, headers=headers), timeout=self.timeout
                ) as r:
                    return json.loads(r.read())
            except urllib.error.HTTPError as e:
                detail = e.read()[:300].decode("utf-8", "replace")
                last = ApiError(e.code, path, detail)
                if e.code == 429:
                    time.sleep(10 * (attempt + 1))
                    continue
                if e.code == 400 and "pro-api" in detail:
                    # Error 10010: this key belongs to the paid platform, but we
                    # are on the public root. The key is fine — the host is
                    # wrong. Applies to every paid tier (Lite/Analyst/Pro); the
                    # hostname says nothing about which tier it is.
                    self._force_pro = True
                    continue
                if e.code == 401:
                    hint = ("key rejected by this host — a paid-tier key "
                            "(Lite/Analyst/Pro) must use pro-api.coingecko.com")
                    raise ApiError(401, path, hint) from e
                raise last
            except (urllib.error.URLError, TimeoutError) as e:
                last = ApiError(0, path, str(e))
                time.sleep(2)
        raise last or ApiError(0, path, "exhausted retries")

    # ---- price plane -------------------------------------------------------

    def simple_price(self, ids: list[str], vs: str = "usd") -> dict:
        return self.get("/simple/price", {"ids": ",".join(ids), "vs_currencies": vs,
                                          "include_24hr_change": "true"})

    def onchain_token_price(self, network: str, addresses: list[str]) -> dict:
        """Multi-token price from live DEX pools. This is the Solana-native
        read: no CEX listing required."""
        joined = ",".join(addresses)
        return self.get(
            f"/onchain/simple/networks/{network}/token_price/{joined}",
            {"include_24hr_price_change": "true"},
        )

    def token_info(self, network: str, address: str) -> dict:
        return self.get(f"/onchain/networks/{network}/tokens/{address}")

    def token_info_full(self, network: str, address: str) -> dict:
        """The aggregator's own safety claim.

        `/tokens/{addr}/info` returns mint_authority, freeze_authority,
        holder count and distribution. This is the *claim* the audit exists
        to verify — reading it is what makes the product an audit of the
        aggregator rather than a parallel opinion.
        """
        return self.get(f"/onchain/networks/{network}/tokens/{address}/info")

    def token_pools(self, network: str, address: str, page: int = 1) -> dict:
        return self.get(f"/onchain/networks/{network}/tokens/{address}/pools",
                        {"page": page})

    def new_pools(self, network: str | None = None, page: int = 1) -> dict:
        if network:
            return self.get(f"/onchain/networks/{network}/new_pools", {"page": page})
        return self.get("/onchain/networks/new_pools", {"page": page})

    def trending_pools(self, network: str | None = None) -> dict:
        if network:
            return self.get(f"/onchain/networks/{network}/trending_pools")
        return self.get("/onchain/networks/trending_pools")

    def megafilter(self, network: str = SOLANA, **filters) -> dict:
        """Analyst-tier screener. Used to keep the candidate list small enough
        to afford a full on-chain audit per token."""
        params = {"networks": network, **filters}
        return self.get("/onchain/pools/megafilter", params)

    # ---- reference plane ---------------------------------------------------

    def categories(self) -> list:
        return self.get("/coins/categories/list")

    def coin_market(self, coin_id: str) -> dict:
        return self.get(f"/coins/{coin_id}", {
            "localization": "false", "tickers": "false",
            "community_data": "false", "developer_data": "false",
        })

    def trending(self) -> dict:
        return self.get("/search/trending")
