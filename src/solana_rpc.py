"""Solana RPC client — pure stdlib, no dependencies.

Every risk verdict in this project is derived from on-chain state read through
this module, not from an aggregator's opinion. That is the whole point: a scout
that republishes a screener's score is a skin, not a product.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

DEFAULT_RPC = "https://api.mainnet-beta.solana.com"

TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"


class RpcError(RuntimeError):
    pass


class SolanaRpc:
    def __init__(self, url: str = DEFAULT_RPC, timeout: int = 25):
        self.url = url
        self.timeout = timeout

    def call(self, method: str, params: list, retries: int = 4):
        payload = json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
        ).encode()
        req = urllib.request.Request(
            self.url,
            data=payload,
            headers={"Content-Type": "application/json", "User-Agent": "groundtruth/1.0"},
        )

        # The public mainnet-beta endpoint is aggressively rate limited and
        # returns 429 for bursts. Back off rather than dropping the check,
        # because a missing check reads as "safe" in the verdict.
        last: Exception | None = None
        for attempt in range(retries):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    body = json.loads(r.read())
                break
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < retries - 1:
                    time.sleep(1.5 * (attempt + 1))
                    last = e
                    continue
                raise RpcError(f"HTTP {e.code} from RPC: {method}") from e
            except (urllib.error.URLError, TimeoutError) as e:
                if attempt < retries - 1:
                    time.sleep(1.5 * (attempt + 1))
                    last = e
                    continue
                raise RpcError(f"network failure on {method}: {e}") from e
        else:
            raise RpcError(f"rate limited after {retries} attempts: {method}") from last

        if "error" in body:
            raise RpcError(f"{method}: {body['error'].get('message', body['error'])}")
        return body.get("result")

    def mint_info(self, mint: str) -> dict:
        """Read the mint account directly. Authoritative source for supply,
        decimals, and whether the issuer can still mint or freeze."""
        res = self.call("getAccountInfo", [mint, {"encoding": "jsonParsed"}])
        value = (res or {}).get("value")
        if not value:
            return {"exists": False}

        data = value.get("data") or {}
        parsed = data.get("parsed") if isinstance(data, dict) else None
        if not parsed or parsed.get("type") != "mint":
            return {
                "exists": True,
                "owner_program": value.get("owner"),
                "parsed": False,
            }

        info = parsed.get("info", {})
        supply_raw = int(info.get("supply", "0"))
        decimals = int(info.get("decimals", 0))
        return {
            "exists": True,
            "parsed": True,
            "owner_program": value.get("owner"),
            "decimals": decimals,
            "supply_raw": supply_raw,
            "supply_ui": supply_raw / (10 ** decimals) if decimals else supply_raw,
            "mint_authority": info.get("mintAuthority"),
            "freeze_authority": info.get("freezeAuthority"),
            "is_initialized": info.get("isInitialized"),
        }

    def largest_accounts(self, mint: str, limit: int = 20) -> dict:
        """Holder concentration straight from the ledger."""
        res = self.call("getTokenLargestAccounts", [mint])
        value = (res or {}).get("value") or []
        return {
            "count": len(value),
            "accounts": [
                {"address": a.get("address"), "amount_raw": a.get("amount"), "ui": a.get("uiAmountString")}
                for a in value[:limit]
            ],
        }

    def signature_count(self, mint: str, limit: int = 1000) -> int:
        """Transactions that have touched this mint. A mint created minutes ago
        has very few; a live market has thousands."""
        try:
            res = self.call("getSignaturesForAddress", [mint, {"limit": limit}])
        except RpcError:
            return -1
        return len(res or [])
