# Arcanum LP & Execution Desk

**Solana LP Position Planner with a real fees-vs-impermanent-loss backtest, a same-pair pool comparison and a swap execution-risk guard**  
Built for the **CoinGecko API × Superteam Solana "Long Tail" Hackathon (Trading & Financial Markets Track, Dec 1–15, 2026)**.

- **Live App**: https://arcanumfleet.tech/lpdesk
- **Attribution**: Data powered by [CoinGecko API](https://www.coingecko.com/en/api) · On-chain data provided by [GeckoTerminal](https://www.geckoterminal.com)

## Built from Dec 1, 2026
Started Dec 3, 2026, inside the Dec 1–15 build window. Built from scratch as a standalone Trading & Financial Markets tool (`desk_engine.py`, `index.html`, LP Impermanent Loss simulator, Swap Execution-Risk calculator, and auditable `decisions.jsonl` export).

## How CoinGecko API Is Used
| Endpoint | What it powers |
| --- | --- |
| `GET /onchain/pools/megafilter?networks=solana` | live Solana pool screen (>= $50K liquidity and 24h volume) |
| `GET /onchain/networks/solana/pools/{pool}/ohlcv/day?currency=token` | up to 30 days of daily price and volume that drive the LP backtest (fees vs impermanent loss) |
| `GET /onchain/networks/solana/pools/{pool}` | pool liquidity and token pair for the backtest |
| `GET /onchain/networks/solana/tokens/{mint}/pools` | finds every real pool for the same pair (matched by exact mint) for the comparison table |
| `GET /onchain/networks/solana/pools/{pool}/ohlcv/hour` | 24h candles and realized volatility |
| `GET /coins/markets?category=xstocks-ecosystem` | tokenized stocks lane (NVDAx, TSLAx and more) |
| `GET /onchain/networks/solana/tokens/{mint}/info` | token security (GT Score, mint and freeze authority, holders) |
| `GET /onchain/networks/solana/tokens/{mint}/top_traders` | smart money check |

Every live call (c1, c2, ...) shows its path, HTTP status, latency and a raw JSON sample.

## The LP backtest
- For a selected pool it replays real daily history for the last 7 and 30 days and reports fees earned, impermanent loss, net return versus simply holding, and annualized fee APR.
- The fee tier is an assumption because CoinGecko returns no per-pool fee, so the default is a documented heuristic (0.01% stable pairs, about 0.25% for flat-fee AMMs, otherwise 0.04% / 0.25% / 1.00% by pool size) that you can override.
- Liquidity is held at today's value and the math is full-range constant-product, so concentrated-liquidity pools are approximated. This is a backtest of history, not a forecast.
- Fee APRs that come from a volume spike are flagged instead of being shown as a sustainable yield.
- The same-pair table ranks every real pool for the pair by backtested net return.

## How Solana Is Used
- Live Solana DEX pool depth, volume-to-liquidity ratio, backtested fee APR, constant-product price impact sizing (`Safe 1% Max Clip`), and Solana tokenized equities (`xStocks`).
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
- The product is an LP planner: a real fees-versus-impermanent-loss backtest and a same-pair pool comparison. The Builder Kit Screener recipe has neither.
- The swap execution-risk guard sizes a safe trade from constant-product price impact.
- The screener-style check cards, weighted score card, decision log and Telegram preview are collapsed under Extras and are not the product.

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
