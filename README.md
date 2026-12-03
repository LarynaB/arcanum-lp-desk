# Arcanum LP & Execution Desk

**Solana LP Position Planner, Impermanent Loss Simulator & Swap Execution-Risk Calculator**  
Built for the **CoinGecko API × Superteam Solana "Long Tail" Hackathon (Trading & Financial Markets Track, Dec 1–15, 2026)**.

- **Live App**: https://arcanumfleet.tech/lpdesk
- **Attribution**: Data by [CoinGecko API](https://www.coingecko.com/en/api)

## Built From Dec 3, 2026
Built from scratch as a standalone Trading & Financial Markets tool (`desk_engine.py`, `index.html`, LP Impermanent Loss simulator, Swap Execution-Risk calculator, and auditable `decisions.jsonl` export).

## How CoinGecko API Is Used
- **`GET /api/v3/onchain/pools/megafilter`** (Analyst Pro): Screens live Solana DEX pools (Raydium, Orca, Meteora, PumpSwap) above `$50K` liquidity and `$50K` 24h volume.
- **`GET /api/v3/coins/markets?category=xstocks-ecosystem`**: Tracks Solana tokenized stocks / RWAs (`NVDAx`, `TSLAx`, `CRCLx`, `QQQx`) ranked by 24h volume.
- **`GET /api/v3/onchain/networks/solana/pools/{pool}/ohlcv/hour`**: Pulls 24h hourly OHLCV candles to compute realized volatility and 24h price range alongside the Impermanent Loss curve.
- **Verifiable Provenance**: Every live call (`c1`, `c2`, `c3`) displays its exact CoinGecko path, HTTP status, latency (`ms`), and raw JSON sample.

## How Solana Is Used
- Live Solana DEX pool depth, volume-to-liquidity ratio, fee APR estimation, constant-product price impact sizing (`Safe 1% Max Clip`), and Solana tokenized equities (`xStocks`).
- Auditable `decisions.jsonl` log export for traders and LPs.

## Quickstart
```bash
git clone https://github.com/LarynaB/arcanum-lp-desk.git
cd arcanum-lp-desk
cp .env.example .env
# Add your CoinGecko Analyst Pro API key to .env
pip install httpx fastapi uvicorn
python3 -c "import asyncio; from desk_engine import fetch_lp_pools; print(asyncio.run(fetch_lp_pools())['pools_count'])"
```

## Screenshots & Demo Video
- Demo video (<= 3 min): _Coming soon_

### 1. LP Position Planner, Impermanent Loss Curve & Swap Execution Guard
![Arcanum LP & Execution Desk Workbench](screenshots/01_lp_workbench.png)

### 2. Live Solana Megafilter Pools & Verifiable CoinGecko API Call Trace (`c1`–`c3`)
![Solana Megafilter Pools & API Trace](screenshots/02_pools_and_trace.png)
