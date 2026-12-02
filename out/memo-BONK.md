# BONK — Bonk

`DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263`  ·  audited 2026-12-02 09:58 UTC

**NO BLOCKING FINDING** — checks passed on the evidence available below.

| | |
|---|---|
| Issuer class | `established` _(curated registry — assertion, not measurement)_ |
| On-chain supply | 87,994,264,218,578 BONK _(Solana RPC)_ |
| DEX liquidity | unknown — CoinGecko returned no pool _(unavailable)_ |

**Findings:** ⚪ LOW 2 · 🟢 OK 2

## Findings

### ⚪ LOW — Holder concentration could not be read

getTokenLargestAccounts returned nothing. Treat concentration as unknown, not as safe.

### ⚪ LOW — Liquidity could not be read

CoinGecko did not return pool data for this token (rate limit or no indexed pool). Depth is unknown, not zero. Do not size a position against an unknown pool.

_Evidence:_ `reason`=token_pools: HTTP 401

### 🟢 OK — Mint authority revoked

mintAuthority is null, so total supply is fixed. This one cannot be inflated.

_Evidence:_ `supply_ui`=87994264218578.25

### 🟢 OK — Freeze authority revoked

freezeAuthority is null. Holders cannot be individually frozen.

_Evidence:_ 

## What this audit does not know

- Holder distribution unavailable
- No pool liquidity reported by CoinGecko

## Sources

- Solana RPC `getAccountInfo` (jsonParsed) — mint authority, freeze authority, supply
- Solana RPC `getTokenLargestAccounts` — holder concentration
- CoinGecko `/onchain/networks/solana/tokens/DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263` — price, FDV, reserve

_Data from CoinGecko API. On-chain state read directly from Solana mainnet-beta._