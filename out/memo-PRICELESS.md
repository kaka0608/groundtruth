# PRICELESS

`3Y7mZPxjP4yrmipdKc2pjRBqBcwYUYpnrsZK72oopump`  ·  audited 2026-12-02 12:02 UTC

**NO BLOCKING FINDING** — checks passed on the evidence available below.

| | |
|---|---|
| Issuer class | `unknown` _(measured)_ |
| On-chain supply | 1,000,000,000 PRICELESS _(Solana RPC)_ |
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

_Evidence:_ `supply_ui`=1000000000.0

### 🟢 OK — Freeze authority revoked

freezeAuthority is null. Holders cannot be individually frozen.

_Evidence:_ 

## What this audit does not know

- Holder distribution unavailable
- No pool liquidity reported by CoinGecko
- Token-2022 mint — extensions (fees, hooks, delegates) not inspected

## Sources

- Solana RPC `getAccountInfo` (jsonParsed) — mint authority, freeze authority, supply
- Solana RPC `getTokenLargestAccounts` — holder concentration
- CoinGecko `/onchain/networks/solana/tokens/3Y7mZPxjP4yrmipdKc2pjRBqBcwYUYpnrsZK72oopump` — price, FDV, reserve

_Data from CoinGecko API. On-chain state read directly from Solana mainnet-beta._