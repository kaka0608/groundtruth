# USDC — USD Coin

`EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v`  ·  audited 2026-12-02 10:29 UTC

**NO BLOCKING FINDING** — checks passed on the evidence available below.

| | |
|---|---|
| Issuer class | `established` _(curated registry — assertion, not measurement)_ |
| On-chain supply | 8,356,567,761 USDC _(Solana RPC)_ |
| DEX liquidity | unknown — CoinGecko returned no pool _(unavailable)_ |

**Findings:** ⚪ LOW 3 · 🟢 OK 1

## Findings

### ⚪ LOW — Freeze authority held by an established issuer

freezeAuthority = 7dGbd2QZcCKcTndnHcTL8q7SMVXAkp688NTQYwrRCrar. For a large issuer this is a compliance control (sanctions, court orders), not a honeypot switch. It does mean a specific account can be frozen — relevant if you are the one being frozen, irrelevant to market risk.

_Evidence:_ `freeze_authority`=7dGbd2QZcCKcTndnHcTL8q7SMVXAkp688NTQYwrRCrar, `issuer_class`=established

### ⚪ LOW — Holder concentration could not be read

getTokenLargestAccounts returned nothing. Treat concentration as unknown, not as safe.

### ⚪ LOW — Liquidity could not be read

CoinGecko did not return pool data for this token (rate limit or no indexed pool). Depth is unknown, not zero. Do not size a position against an unknown pool.

_Evidence:_ `reason`=token_pools: HTTP 401

### 🟢 OK — Mint authority held by an established issuer

mintAuthority = BJE5MMbqXjVwjAF7oxwPYXnTXDyspzZyt4vwenNw5ruG. On a large, deep, widely held asset this is a normal issuer control (supply policy, redemptions), not a rug switch. It does mean supply is not fixed — treat reported supply as current, not final. This verdict is explicitly conditioned on scale: the same flag on a thin new token is critical.

_Evidence:_ `mint_authority`=BJE5MMbqXjVwjAF7oxwPYXnTXDyspzZyt4vwenNw5ruG, `issuer_class`=established, `supply_ui`=8356567760.962089

## What this audit does not know

- Holder distribution unavailable
- No pool liquidity reported by CoinGecko

## Sources

- Solana RPC `getAccountInfo` (jsonParsed) — mint authority, freeze authority, supply
- Solana RPC `getTokenLargestAccounts` — holder concentration
- CoinGecko `/onchain/networks/solana/tokens/EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v` — price, FDV, reserve

_Data from CoinGecko API. On-chain state read directly from Solana mainnet-beta._