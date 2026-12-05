# Arcanum LP & Execution Desk

**Solana LP Position Planner, Impermanent Loss Simulator & Swap Execution-Risk Calculator**  
Built for the **CoinGecko API × Superteam Solana "Long Tail" Hackathon (Trading & Financial Markets Track, Dec 1–15, 2026)**.

- **Live App**: https://arcanumfleet.tech/lpdesk
- **Attribution**: Data powered by [CoinGecko API](https://www.coingecko.com/en/api) · On-chain data provided by [GeckoTerminal](https://www.geckoterminal.com)

## Built from Dec 1, 2026
Started Dec 3, 2026, inside the Dec 1–15 build window: Built from scratch as a standalone Trading & Financial Markets tool (`desk_engine.py`, `index.html`, LP Impermanent Loss simulator, Swap Execution-Risk calculator, and auditable `decisions.jsonl` export).

## How CoinGecko API Is Used
| Endpoint | What it powers |
| --- | --- |
| `GET /onchain/pools/megafilter?networks=solana` | live Solana LP pool screen (>= $50K liquidity and 24h volume) |
| `GET /coins/markets?category=xstocks-ecosystem` | tokenized stocks lane (NVDAx, TSLAx and more) |
| `GET /onchain/networks/solana/pools/{pool}/ohlcv/hour` | 24h candles, realized volatility and price range next to the impermanent loss curve |
| `GET /onchain/networks/solana/tokens/{mint}/info` | token security (GT Score, mint and freeze authority, holders) |
| `GET /onchain/networks/solana/tokens/{mint}/top_traders` | smart money check |

Every live call (c1, c2, ...) shows its path, HTTP status, latency and a raw JSON sample.

## How Solana Is Used
- Live Solana DEX pool depth, volume-to-liquidity ratio, fee APR estimation, constant-product price impact sizing (`Safe 1% Max Clip`), and Solana tokenized equities (`xStocks`).
- Auditable `decisions.jsonl` log export for traders and LPs.

## Quickstart
```bash
git clone https://github.com/LarynaB/arcanum-lp-desk.git
cd arcanum-lp-desk
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# then put your CoinGecko API key in .env
python server.py
```
Open http://localhost:8000. Without a key the page shows a clear 'No CoinGecko API key found' message.

## How this differs from the Builder Kit recipes
- the core product is an LP position planner with an impermanent loss curve and fee APR estimate, which no recipe has;
- a swap execution-risk guard that sizes a safe trade from constant-product price impact;
- the screener-style check cards and decision log are supporting extras, not the product.

## Screenshots & Demo Video
- **Demo video (<= 3 min)**: https://youtu.be/S5fWwL0WcTg

### 1. LP Position Planner, Labeled IL Curve, Swap Execution Guard & Log-Log Scatter Plot
![Arcanum LP & Execution Desk Workbench](screenshots/01_lp_workbench.png)

### 2. Pool Check Cards (Security · Smart Money · 6-Window Momentum), Weighted Score Card & Decision Log
![Check Cards, Score Card & Decision Log](screenshots/02_checks_score_log.png)

### 3. Telegram Bot Alert Preview & Solana Tokenized Stocks (xStocks RWA Lane)
![Telegram Alert & xStocks RWA Lane](screenshots/03_telegram_and_rwa.png)

### 4. Live Solana Megafilter Pools & Verifiable CoinGecko API Call Trace (`c1`–`c3`)
![Solana Megafilter Pools & API Trace](screenshots/04_pools_and_trace.png)

## License
MIT, see LICENSE.
