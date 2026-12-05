"""
Arcanum LP & Execution Desk — Solana LP Position Planner, Impermanent Loss Simulator & Swap Execution-Risk Calculator
Built for the CoinGecko API x Superteam Solana "Long Tail" Hackathon (Trading & Financial Markets Track, Dec 1-15, 2026).
Attribution: Data by CoinGecko API.
"""

import math
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import httpx

ATTRIBUTION = "Data by CoinGecko API"
PRO_API_ROOT = "https://pro-api.coingecko.com/api/v3"

_POOL_CACHE: Dict[str, Any] = {}
_OHLCV_CACHE: Dict[str, Dict[str, Any]] = {}
POOL_CACHE_TTL = 45
OHLCV_CACHE_TTL = 60

_CG_ENV_VARS = (
    "COINGECKO_ANALYSTPLAN_KEY",
    "COINGECKO_ANALYST_KEY",
    "COINGECKO_API_KEY",
    "CG_API_KEY",
)

_SOLANA_ADDR_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


def _get_cg_key() -> str:
    for var in _CG_ENV_VARS:
        val = os.getenv(var, "").strip()
        if val:
            return val
    # Optional: read the CoinGecko key from a .env file next to this module (gitignored),
    # or from the file named by COINGECKO_ENV_FILE. Only COINGECKO_* key names are read; the value is never logged.
    env_file = Path(os.getenv("COINGECKO_ENV_FILE", "").strip() or (Path(__file__).resolve().parent / ".env"))
    if env_file.is_file():
        try:
            for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip() in _CG_ENV_VARS:
                    val = v.strip().strip('"').strip("'")
                    if val and not val.lower().startswith("your_"):
                        return val
        except OSError:
            pass
    return ""


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        return float(val) if val is not None else default
    except (TypeError, ValueError):
        return default


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize_pool(raw: Dict[str, Any], lane: str = "crypto") -> Dict[str, Any]:
    attrs = raw.get("attributes") or {}
    rel = raw.get("relationships") or {}
    dex_id = ((rel.get("dex") or {}).get("data") or {}).get("id") or "solana-dex"

    name = attrs.get("name") or "UNKNOWN"
    address = attrs.get("address") or ""
    price_usd = _safe_float(attrs.get("base_token_price_usd"))
    liq_usd = _safe_float(attrs.get("reserve_in_usd"))
    vol_24h = _safe_float((attrs.get("volume_usd") or {}).get("h24"))
    vol_6h = _safe_float((attrs.get("volume_usd") or {}).get("h6"))
    chg_24h = _safe_float((attrs.get("price_change_percentage") or {}).get("h24"))
    chg_1h = _safe_float((attrs.get("price_change_percentage") or {}).get("h1"))

    tx_all = attrs.get("transactions") or {}
    tx_24h = tx_all.get("h24") or {}
    buys = int(tx_24h.get("buys") or 0)
    sells = int(tx_24h.get("sells") or 0)

    momentum_6w: Dict[str, int] = {}
    for w in ("m5", "m15", "m30", "h1", "h6", "h24"):
        tw = tx_all.get(w) or {}
        b, s = int(tw.get("buys") or 0), int(tw.get("sells") or 0)
        momentum_6w[w] = round((b / (b + s)) * 100) if (b + s) > 0 else 50

    base_id = ((rel.get("base_token") or {}).get("data") or {}).get("id") or ""
    base_mint = base_id.replace("solana_", "", 1) if base_id.startswith("solana_") else base_id

    vol_to_liq = round(vol_24h / liq_usd, 3) if liq_usd > 0 else 0.0
    # Fee APR at 0.25% standard AMM fee = (24h Vol * 0.0025 / Liquidity) * 365
    est_apr_25bps = round(vol_to_liq * 0.0025 * 365 * 100, 1)
    # Constant-product AMM: ~1% price impact occurs near trade_size = 0.5% of pool reserve
    safe_clip_1pct = round(liq_usd * 0.005, 0)

    if liq_usd >= 500_000:
        depth_tier = "DEEP_LIQUIDITY"
    elif liq_usd >= 100_000:
        depth_tier = "STANDARD"
    else:
        depth_tier = "THIN_HIGH_SLIPPAGE"

    return {
        "lane": lane,
        "name": name,
        "dex": dex_id,
        "pool_address": address,
        "base_mint": base_mint,
        "price_usd": round(price_usd, 6),
        "liquidity_usd": round(liq_usd, 2),
        "volume_24h_usd": round(vol_24h, 2),
        "volume_6h_usd": round(vol_6h, 2),
        "change_24h_pct": round(chg_24h, 2),
        "change_1h_pct": round(chg_1h, 2),
        "buys_24h": buys,
        "sells_24h": sells,
        "momentum_6w": momentum_6w,
        "security": {},
        "smart_money": {},
        "vol_to_liq": vol_to_liq,
        "est_apr_25bps": min(est_apr_25bps, 9999.0),
        "safe_clip_1pct_usd": safe_clip_1pct,
        "depth_tier": depth_tier,
    }


async def fetch_lp_pools() -> Dict[str, Any]:
    """
    Two-lane live Solana LP & Execution feed powered by CoinGecko Analyst Pro:
    - c1: /onchain/pools/megafilter (Solana crypto DEX pools with >=$50K liquidity & >=$50K 24h volume)
    - c2: /coins/markets?category=xstocks-ecosystem (Tokenized stocks / RWAs on Solana)
    """
    now = time.time()
    if _POOL_CACHE and (now - _POOL_CACHE.get("ts", 0) < POOL_CACHE_TTL):
        return _POOL_CACHE["payload"]

    cg_key = _get_cg_key()
    headers = {"x-cg-pro-api-key": cg_key, "Accept": "application/json"} if cg_key else {"Accept": "application/json"}
    api_calls: List[Dict[str, Any]] = []
    pools: List[Dict[str, Any]] = []
    rwa_markets: List[Dict[str, Any]] = []

    async with httpx.AsyncClient(timeout=14.0) as client:
        # c1: Analyst-exclusive Megafilter for Solana DEX pools
        mf_path = "/onchain/pools/megafilter?networks=solana&reserve_in_usd_min=50000&h24_volume_usd_min=50000&sort=h24_volume_usd_desc"
        t0 = time.perf_counter()
        try:
            r1 = await client.get(f"{PRO_API_ROOT}{mf_path}", headers=headers)
            lat1 = int((time.perf_counter() - t0) * 1000)
            raw_pools = r1.json().get("data", []) if r1.status_code == 200 else []
            pools = [_normalize_pool(p, lane="crypto") for p in raw_pools[:18]]
            api_calls.append({
                "id": "c1",
                "tool": "megafilter_solana_pools",
                "method": "GET",
                "path": mf_path,
                "status": r1.status_code,
                "latency_ms": lat1,
                "summary": f"Screened {len(pools)} Solana DEX pools (>=$50K liq & >=$50K 24h vol) via CoinGecko Megafilter",
                "sample": [{"name": p["name"], "dex": p["dex"], "liq": p["liquidity_usd"], "vol24h": p["volume_24h_usd"]} for p in pools[:3]],
            })
        except Exception as exc:
            api_calls.append({"id": "c1", "tool": "megafilter_solana_pools", "method": "GET", "path": mf_path, "status": 0, "latency_ms": 0, "summary": str(exc), "sample": []})

        # c2: Tokenized Stocks / RWA Lane (xStocks Ecosystem on Solana)
        rwa_path = "/coins/markets?vs_currency=usd&category=xstocks-ecosystem&order=volume_desc&per_page=10"
        t1 = time.perf_counter()
        try:
            r2 = await client.get(f"{PRO_API_ROOT}{rwa_path}", headers=headers)
            lat2 = int((time.perf_counter() - t1) * 1000)
            raw_rwa = r2.json() if r2.status_code == 200 and isinstance(r2.json(), list) else []
            for item in raw_rwa[:8]:
                rwa_markets.append({
                    "id": item.get("id") or "",
                    "symbol": str(item.get("symbol") or "").upper(),
                    "name": item.get("name") or "",
                    "price_usd": round(_safe_float(item.get("current_price")), 4),
                    "volume_24h_usd": round(_safe_float(item.get("total_volume")), 2),
                    "market_cap_usd": round(_safe_float(item.get("market_cap")), 2),
                    "change_24h_pct": round(_safe_float(item.get("price_change_percentage_24h")), 2),
                })
            api_calls.append({
                "id": "c2",
                "tool": "screen_rwa_xstocks",
                "method": "GET",
                "path": rwa_path,
                "status": r2.status_code,
                "latency_ms": lat2,
                "summary": f"Loaded {len(rwa_markets)} tokenized Solana stocks (xStocks RWA lane) ranked by 24h volume",
                "sample": rwa_markets[:3],
            })
        except Exception as exc:
            api_calls.append({"id": "c2", "tool": "screen_rwa_xstocks", "method": "GET", "path": rwa_path, "status": 0, "latency_ms": 0, "summary": str(exc), "sample": []})

        # c3+: Enrich top 4 pools with Security (/tokens/{mint}/info) + Smart Money (/tokens/{mint}/top_traders)
        for p in pools[:4]:
            mint = p.get("base_mint") or ""
            if not _SOLANA_ADDR_RE.match(mint):
                continue
            try:
                ri = await client.get(f"{PRO_API_ROOT}/onchain/networks/solana/tokens/{mint}/info", headers=headers)
                if ri.status_code == 200:
                    ia = (ri.json().get("data") or {}).get("attributes") or {}
                    p["security"] = {
                        "gt_score": round(_safe_float(ia.get("gt_score")), 1),
                        "mint_auth": ia.get("mint_authority"),
                        "freeze_auth": ia.get("freeze_authority"),
                        "holders_count": (ia.get("holders") or {}).get("count"),
                    }
            except Exception:
                pass
            try:
                rt = await client.get(f"{PRO_API_ROOT}/onchain/networks/solana/tokens/{mint}/top_traders?traders=10&sort=realized_pnl_usd_desc", headers=headers)
                if rt.status_code == 200:
                    traders = ((rt.json().get("data") or {}).get("attributes") or {}).get("traders") or []
                    holding = sum(1 for t in traders if _safe_float(t.get("token_balance")) > 0)
                    exited = max(0, len(traders) - holding)
                    top3 = [
                        {
                            "addr": str(t.get("address") or "")[:4] + "…" + str(t.get("address") or "")[-4:],
                            "pnl_usd": round(_safe_float(t.get("realized_pnl_usd")), 0),
                            "status": "HOLDING" if _safe_float(t.get("token_balance")) > 0 else "EXITED",
                        }
                        for t in traders[:3]
                    ]
                    p["smart_money"] = {"total": len(traders), "holding": holding, "exited": exited, "top3": top3}
            except Exception:
                pass

    payload = {
        "ok": True,
        "attribution": ATTRIBUTION,
        "data_source": "coingecko-analyst-pro" if cg_key else "public",
        "scanned_at": _utc_now_iso(),
        "pools_count": len(pools),
        "rwa_count": len(rwa_markets),
        "pools": pools,
        "rwa_markets": rwa_markets,
        "api_calls": api_calls,
    }
    _POOL_CACHE["ts"] = now
    _POOL_CACHE["payload"] = payload
    return payload


async def fetch_pool_ohlcv(pool_address: str) -> Dict[str, Any]:
    """
    Fetch 24h hourly OHLCV candles for a Solana pool via CoinGecko Analyst Pro
    and compute realized 24h range & volatility for LP Impermanent Loss comparison.
    """
    pool_address = (pool_address or "").strip()
    if not _SOLANA_ADDR_RE.match(pool_address):
        return {"ok": False, "error": "Invalid Solana pool address."}

    now = time.time()
    cached = _OHLCV_CACHE.get(pool_address)
    if cached and (now - cached["ts"] < OHLCV_CACHE_TTL):
        return cached["payload"]

    cg_key = _get_cg_key()
    headers = {"x-cg-pro-api-key": cg_key, "Accept": "application/json"} if cg_key else {"Accept": "application/json"}
    ohlcv_path = f"/onchain/networks/solana/pools/{pool_address}/ohlcv/hour?aggregate=1&limit=24"

    t0 = time.perf_counter()
    candles: List[List[float]] = []
    status_code = 0
    async with httpx.AsyncClient(timeout=12.0) as client:
        try:
            r = await client.get(f"{PRO_API_ROOT}{ohlcv_path}", headers=headers)
            status_code = r.status_code
            if r.status_code == 200:
                attrs = (r.json().get("data") or {}).get("attributes") or {}
                candles = attrs.get("ohlcv_list") or []
        except Exception:
            pass
    lat_ms = int((time.perf_counter() - t0) * 1000)

    # ohlcv_list is newest-first: [ts, open, high, low, close, volume]
    ordered = list(reversed(candles))
    closes = [round(float(c[4]), 8) for c in ordered if len(c) >= 5 and float(c[4]) > 0]
    highs = [float(c[2]) for c in ordered if len(c) >= 5]
    lows = [float(c[3]) for c in ordered if len(c) >= 5 and float(c[3]) > 0]

    range_24h_pct = round(((max(highs) - min(lows)) / min(lows)) * 100, 2) if (highs and lows and min(lows) > 0) else 0.0
    # Annualized hourly log-return volatility
    ann_vol_pct = 0.0
    if len(closes) >= 3:
        rets = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes)) if closes[i - 1] > 0]
        if rets:
            mean_r = sum(rets) / len(rets)
            var_r = sum((r - mean_r) ** 2 for r in rets) / max(1, len(rets) - 1)
            ann_vol_pct = round(math.sqrt(var_r) * math.sqrt(24 * 365) * 100, 1)

    payload = {
        "ok": True,
        "attribution": ATTRIBUTION,
        "pool_address": pool_address,
        "candles_count": len(closes),
        "closes": closes,
        "high_24h": round(max(highs), 8) if highs else 0.0,
        "low_24h": round(min(lows), 8) if lows else 0.0,
        "range_24h_pct": range_24h_pct,
        "annualized_vol_pct": ann_vol_pct,
        "api_call": {
            "id": "c3",
            "tool": "get_pool_ohlcv_24h",
            "method": "GET",
            "path": ohlcv_path,
            "status": status_code,
            "latency_ms": lat_ms,
            "summary": f"Loaded {len(closes)} hourly OHLCV candles (24h range {range_24h_pct}%, ann. vol {ann_vol_pct}%)",
            "sample": ordered[-3:] if ordered else [],
        },
    }
    _OHLCV_CACHE[pool_address] = {"ts": now, "payload": payload}
    return payload
