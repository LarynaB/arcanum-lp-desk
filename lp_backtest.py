"""
LP backtest for Arcanum LP & Execution Desk.

Replays real daily CoinGecko pool OHLCV to answer: "if I had provided liquidity to this pool N days ago,
would trading fees have beaten impermanent loss versus just holding the two tokens?"

Method (full-range constant-product / Uniswap-v2 style math, stated plainly in every response):
  * Price path = daily closes of the pool's base token measured in its quote token (OHLCV currency=token).
  * Impermanent loss at day t = 2*sqrt(r)/(1+r) - 1, with r = price_t / start_price.
  * Fees at day t = daily USD volume * fee tier / (pool liquidity + deposit), summed over the window.
    CoinGecko does not return a per-pool fee tier, so the fee is an explicit assumption: by default a documented
    heuristic (see auto_fee_bps), which you can override with any fee tier.
  * Net vs HODL = cumulative fees + IL (both as % of the starting position value).
  * Pool liquidity is today's value held constant, because historical TVL is not available from OHLCV.
Data powered by CoinGecko API.
"""

import asyncio
import math
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx

try:  # imported as part of a package
    from .desk_engine import ATTRIBUTION, PRO_API_ROOT, _SOLANA_ADDR_RE, _get_cg_key, _safe_float, _utc_now_iso
except ImportError:  # run standalone (python server.py)
    from desk_engine import ATTRIBUTION, PRO_API_ROOT, _SOLANA_ADDR_RE, _get_cg_key, _safe_float, _utc_now_iso

WINDOWS = (7, 30)
CACHE_TTL = 300
_DAY_CACHE: Dict[str, Dict[str, Any]] = {}
_BT_CACHE: Dict[Tuple, Dict[str, Any]] = {}
_PAIR_CACHE: Dict[Tuple, Dict[str, Any]] = {}

ASSUMPTIONS = [
    "Full-range constant-product (Uniswap-v2 style) math. In concentrated pools (CLMM, Whirlpool, DLMM) the average fee yield per dollar of TVL is earned by positions near the current price, so a full-range position would earn less than shown, and a tight range could earn more but lose more to IL.",
    "Fee tier is an assumption because CoinGecko returns no per-pool fee. Default: 0.01% for stable pairs, about 0.25% for flat-fee AMMs (Raydium v4, PumpSwap), otherwise 0.04% / 0.25% / 1.00% by pool size. Choose a tier to override; the numbers recompute.",
    "Pool liquidity is today's value held constant; historical TVL is not in the OHLCV data.",
    "Net vs HODL = cumulative fees + impermanent loss, as a % of the starting position, measured in the pool's quote token.",
    "Today's incomplete UTC day is excluded. This is a backtest, not a forecast.",
]


STABLES = {"USDC", "USDT", "PYUSD", "USDS", "USDG", "DAI", "USDE", "FDUSD", "USD1", "USDY", "EURC"}
FLAT_FEE_DEX_BPS = {"raydium": 25.0, "pumpswap": 25.0}


def auto_fee_bps(name: Optional[str], dex: Optional[str], liquidity_usd: float) -> Tuple[float, str]:
    """Documented heuristic fee tier (basis points) used only when the user has not chosen one."""
    syms = [x.strip().upper() for x in (name or "").split("/")]
    if len(syms) == 2 and all(x in STABLES for x in syms):
        return 1.0, "stable pair: assumed 0.01%"
    if (dex or "") in FLAT_FEE_DEX_BPS:
        b = FLAT_FEE_DEX_BPS[dex]
        return b, f"{dex} charges a flat fee: assumed {b / 100:.2f}%"
    if liquidity_usd >= 5_000_000:
        return 4.0, "deep pool on a concentrated-liquidity DEX: assumed 0.04%"
    if liquidity_usd >= 500_000:
        return 25.0, "mid-size pool: assumed 0.25%"
    return 100.0, "small long-tail pool: assumed 1.00%"


def il_fraction(ratio: float) -> float:
    """Impermanent loss as a fraction (negative or zero) for price ratio r = p_t / p_0."""
    if ratio <= 0:
        return -1.0
    return (2.0 * math.sqrt(ratio)) / (1.0 + ratio) - 1.0


def compute_backtest(
    candles_newest_first: List[List[float]],
    liquidity_usd: float,
    fee_frac: float,
    deposit_usd: float = 10_000.0,
    today_start_ts: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Pure function. candles: [ts, open, high, low, close, volume_usd], newest first, price in quote-token terms.
    Returns per-window summaries (7d / 30d) plus the daily series for the longest window.
    """
    if today_start_ts is None:
        today_start_ts = int(time.time()) // 86400 * 86400
    rows = []
    for c in reversed(candles_newest_first or []):
        if len(c) < 6:
            continue
        ts, o, cl, vol = int(c[0]), _safe_float(c[1]), _safe_float(c[4]), _safe_float(c[5])
        if ts >= today_start_ts or o <= 0 or cl <= 0:
            continue  # skip the incomplete current day and broken candles
        rows.append({"ts": ts, "open": o, "close": cl, "vol": max(0.0, vol)})
    out: Dict[str, Any] = {"days_available": len(rows), "windows": {}, "series": []}
    if len(rows) < 2 or liquidity_usd <= 0:
        return out

    denom = liquidity_usd + max(0.0, deposit_usd)

    def window(n: int) -> Optional[Dict[str, Any]]:
        sub = rows[-n:]
        if len(sub) < 2:
            return None
        p0 = sub[0]["open"]
        cum = 0.0
        series = []
        for r in sub:
            cum += r["vol"] * fee_frac / denom
            ratio = r["close"] / p0
            il = il_fraction(ratio)
            series.append({
                "ts": r["ts"],
                "price_ratio": round(ratio, 6),
                "cum_fees_pct": round(cum * 100, 4),
                "il_pct": round(il * 100, 4),
                "net_pct": round((cum + il) * 100, 4),
                "vol_usd": round(r["vol"], 2),
            })
        days = len(sub)
        fees_pct, il_pct = cum * 100, il_fraction(sub[-1]["close"] / p0) * 100
        net_pct = fees_pct + il_pct
        total_vol = sum(r["vol"] for r in sub)
        return {
            "days": days,
            "fees_pct": round(fees_pct, 3),
            "il_pct": round(il_pct, 3),
            "net_pct": round(net_pct, 3),
            "fees_apr_pct": round(fees_pct * 365 / days, 1),
            "net_apr_pct": round(net_pct * 365 / days, 1),
            "price_change_pct": round((sub[-1]["close"] / p0 - 1) * 100, 2),
            "avg_daily_volume_usd": round(total_vol / days, 2),
            "avg_vol_to_liq": round(total_vol / days / liquidity_usd, 3),
            "max_day_share_of_volume": round(max(r["vol"] for r in sub) / total_vol, 3) if total_vol > 0 else 0.0,
            "_series": series,
        }

    for n in WINDOWS:
        w = window(n)
        if w:
            out["windows"][str(n)] = w
    longest = max((w for w in out["windows"].values()), key=lambda w: w["days"], default=None)
    if longest:
        out["series"] = longest["_series"]
    for w in out["windows"].values():
        w.pop("_series", None)
    out["apr_quality"] = apr_quality(out["windows"])
    return out


def apr_quality(windows: Dict[str, Dict[str, Any]]) -> Dict[str, str]:
    """Flag fee APRs that come from a volume spike rather than steady trading."""
    w7, w30 = windows.get("7"), windows.get("30")
    if not w7 or not w30 or w30["days"] < 14:
        return {"flag": "LIMITED_HISTORY", "reason": "Fewer than 14 complete days of history, so the APR is not stable enough to trust."}
    a7, a30 = w7["fees_apr_pct"], w30["fees_apr_pct"]
    ratio = (a7 / a30) if a30 > 0 else 0.0
    if a30 > 0 and (ratio > 3 or ratio < 1 / 3):
        return {"flag": "SPIKE_DRIVEN", "reason": f"7-day fee APR ({a7:,.0f}%) and 30-day fee APR ({a30:,.0f}%) differ by more than 3x. Volume spike driven, not sustainable."}
    if w30["max_day_share_of_volume"] > 0.4:
        return {"flag": "SPIKE_DRIVEN", "reason": f"One day produced {w30['max_day_share_of_volume'] * 100:.0f}% of the 30-day volume. Volume spike driven, not sustainable."}
    if w30["avg_vol_to_liq"] > 5:
        return {"flag": "HIGH_TURNOVER", "reason": f"Daily volume averages {w30['avg_vol_to_liq']:.1f}x liquidity. That is normal for concentrated pools on major pairs, but on long-tail pools it can mean wash trading, so treat the APR with caution."}
    return {"flag": "STEADY", "reason": "7-day and 30-day fee yields are consistent and no single day dominates volume."}


def _headers() -> Dict[str, str]:
    key = _get_cg_key()
    return {"x-cg-pro-api-key": key, "Accept": "application/json"} if key else {"Accept": "application/json"}


async def _get_json(client: httpx.AsyncClient, path: str, params: Optional[Dict[str, Any]] = None) -> Tuple[int, int, Any]:
    t0 = time.perf_counter()
    try:
        r = await client.get(f"{PRO_API_ROOT}{path}", params=params, headers=_headers())
        body = r.json() if r.status_code == 200 else None
        return r.status_code, int((time.perf_counter() - t0) * 1000), body
    except Exception:
        return 0, int((time.perf_counter() - t0) * 1000), None


async def _fetch_daily(client: httpx.AsyncClient, pool: str) -> Tuple[List[List[float]], Dict[str, Any]]:
    cached = _DAY_CACHE.get(pool)
    if cached and time.time() - cached["ts"] < CACHE_TTL:
        return cached["candles"], cached["call"]
    path = f"/onchain/networks/solana/pools/{pool}/ohlcv/day"
    status, ms, body = await _get_json(client, path, {"aggregate": 1, "limit": 31, "currency": "token"})
    candles = (((body or {}).get("data") or {}).get("attributes") or {}).get("ohlcv_list") or []
    call = {
        "tool": "get_pool_ohlcv_daily", "method": "GET", "path": f"{path}?aggregate=1&limit=31&currency=token",
        "status": status, "latency_ms": ms, "summary": f"Loaded {len(candles)} daily candles for the backtest",
        "sample": candles[:2],
    }
    if candles:
        _DAY_CACHE[pool] = {"ts": time.time(), "candles": candles, "call": call}
    return candles, call


def _clamp_inputs(fee_bps: float, deposit_usd: float) -> Tuple[float, float]:
    """fee_bps <= 0 means 'auto' (heuristic); otherwise clamp to 1..300 bps."""
    fb = _safe_float(fee_bps, 0.0)
    fee_bps = 0.0 if fb <= 0 else min(max(fb, 1.0), 300.0)
    deposit_usd = min(max(_safe_float(deposit_usd, 10_000.0), 100.0), 10_000_000.0)
    return fee_bps, deposit_usd


async def fetch_lp_backtest(pool_address: str, fee_bps: float = 0.0, deposit_usd: float = 10_000.0) -> Dict[str, Any]:
    pool_address = (pool_address or "").strip()
    if not _SOLANA_ADDR_RE.match(pool_address):
        return {"ok": False, "error": "Invalid Solana pool address."}
    fee_bps, deposit_usd = _clamp_inputs(fee_bps, deposit_usd)
    ck = (pool_address, fee_bps, deposit_usd)
    cached = _BT_CACHE.get(ck)
    if cached and time.time() - cached["ts"] < CACHE_TTL:
        return cached["payload"]

    async with httpx.AsyncClient(timeout=15.0) as client:
        pool_path = f"/onchain/networks/solana/pools/{pool_address}"
        (st1, ms1, pool_body), (candles, ohlcv_call) = await asyncio.gather(
            _get_json(client, pool_path), _fetch_daily(client, pool_address)
        )
    data = (pool_body or {}).get("data") or {}
    attrs = data.get("attributes") or {}
    rel = data.get("relationships") or {}
    liq = _safe_float(attrs.get("reserve_in_usd"))
    if not data or liq <= 0 or not candles:
        return {"ok": False, "error": "CoinGecko returned no pool data or daily history for this pool.",
                "api_calls": [{"id": "c4", "tool": "get_pool", "method": "GET", "path": pool_path, "status": st1, "latency_ms": ms1, "summary": "Pool lookup", "sample": []}]}

    dex_id = ((rel.get("dex") or {}).get("data") or {}).get("id")
    if fee_bps > 0:
        eff_bps, fee_reason = fee_bps, "chosen by you"
    else:
        eff_bps, fee_reason = auto_fee_bps(attrs.get("name"), dex_id, liq)
    bt = compute_backtest(candles, liq, eff_bps / 10_000.0, deposit_usd)
    created = attrs.get("pool_created_at") or ""
    payload = {
        "ok": True,
        "attribution": ATTRIBUTION,
        "scanned_at": _utc_now_iso(),
        "pool": {
            "name": attrs.get("name"), "address": pool_address,
            "dex": dex_id,
            "liquidity_usd": round(liq, 2), "created_at": created,
        },
        "fee_bps_requested": fee_bps, "fee_bps": eff_bps,
        "fee_source": f"{fee_reason}; CoinGecko returns no per-pool fee", "deposit_usd": deposit_usd,
        "days_available": bt["days_available"], "windows": bt["windows"], "series": bt["series"],
        "apr_quality": bt.get("apr_quality") or {"flag": "LIMITED_HISTORY", "reason": "Not enough history."},
        "assumptions": ASSUMPTIONS,
        "api_calls": [
            {"id": "c4", "tool": "get_pool", "method": "GET", "path": pool_path, "status": st1, "latency_ms": ms1,
             "summary": f"Pool liquidity ${liq:,.0f}, pair {attrs.get('name')}", "sample": [{"name": attrs.get("name"), "reserve_in_usd": attrs.get("reserve_in_usd")}]},
            {"id": "c5", **ohlcv_call},
        ],
    }
    _BT_CACHE[ck] = {"ts": time.time(), "payload": payload}
    return payload


def _pair_key(base: str, quote: str) -> frozenset:
    return frozenset((base, quote))


async def fetch_pair_comparison(pool_address: str, fee_bps: float = 0.0, deposit_usd: float = 10_000.0) -> Dict[str, Any]:
    """Backtest every real pool for the same token pair (matched by exact mint, so spoof tokens never match) and rank them."""
    pool_address = (pool_address or "").strip()
    if not _SOLANA_ADDR_RE.match(pool_address):
        return {"ok": False, "error": "Invalid Solana pool address."}
    fee_bps, deposit_usd = _clamp_inputs(fee_bps, deposit_usd)
    ck = (pool_address, fee_bps, deposit_usd)
    cached = _PAIR_CACHE.get(ck)
    if cached and time.time() - cached["ts"] < CACHE_TTL:
        return cached["payload"]

    api_calls: List[Dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=15.0) as client:
        pool_path = f"/onchain/networks/solana/pools/{pool_address}"
        st, ms, body = await _get_json(client, pool_path)
        d = (body or {}).get("data") or {}
        rel = d.get("relationships") or {}
        base_id = ((rel.get("base_token") or {}).get("data") or {}).get("id", "")
        quote_id = ((rel.get("quote_token") or {}).get("data") or {}).get("id", "")
        api_calls.append({"id": "c6", "tool": "get_pool", "method": "GET", "path": pool_path, "status": st, "latency_ms": ms,
                          "summary": "Resolved the selected pool's token pair", "sample": [{"base": base_id, "quote": quote_id}]})
        if not base_id or not quote_id:
            return {"ok": False, "error": "Could not resolve this pool's token pair.", "api_calls": api_calls}
        base_mint = base_id.replace("solana_", "", 1)
        want = _pair_key(base_id, quote_id)

        found: Dict[str, Dict[str, Any]] = {}
        pages = await asyncio.gather(*[
            _get_json(client, f"/onchain/networks/solana/tokens/{base_mint}/pools", {"page": p}) for p in (1, 2, 3)
        ])
        for i, (pst, pms, pbody) in enumerate(pages):
            n_match = 0
            for p in (pbody or {}).get("data") or []:
                r = p.get("relationships") or {}
                b = ((r.get("base_token") or {}).get("data") or {}).get("id", "")
                q = ((r.get("quote_token") or {}).get("data") or {}).get("id", "")
                if _pair_key(b, q) != want:
                    continue
                a = p.get("attributes") or {}
                addr = a.get("address")
                if not addr:
                    continue
                n_match += 1
                found[addr] = {
                    "address": addr, "name": a.get("name"),
                    "dex": ((r.get("dex") or {}).get("data") or {}).get("id"),
                    "liquidity_usd": _safe_float(a.get("reserve_in_usd")),
                    "volume_24h_usd": _safe_float((a.get("volume_usd") or {}).get("h24")),
                }
            api_calls.append({"id": f"c{7 + i}", "tool": "get_token_pools", "method": "GET",
                              "path": f"/onchain/networks/solana/tokens/{base_mint}/pools?page={i + 1}", "status": pst, "latency_ms": pms,
                              "summary": f"{n_match} pools matched the exact same pair", "sample": []})
        # always include the selected pool
        if pool_address not in found:
            a = d.get("attributes") or {}
            found[pool_address] = {"address": pool_address, "name": a.get("name"),
                                   "dex": ((rel.get("dex") or {}).get("data") or {}).get("id"),
                                   "liquidity_usd": _safe_float(a.get("reserve_in_usd")),
                                   "volume_24h_usd": _safe_float((a.get("volume_usd") or {}).get("h24"))}
        cands = [c for c in found.values() if c["liquidity_usd"] >= 10_000 or c["address"] == pool_address]
        cands.sort(key=lambda c: c["liquidity_usd"], reverse=True)
        cands = cands[:6]
        if all(c["address"] != pool_address for c in cands):
            cands = cands[:5] + [found[pool_address]]

        daily = await asyncio.gather(*[_fetch_daily(client, c["address"]) for c in cands])

    rows = []
    for c, (candles, call) in zip(cands, daily):
        if fee_bps > 0:
            eff, why = fee_bps, "chosen by you"
        else:
            eff, why = auto_fee_bps(c["name"], c["dex"], c["liquidity_usd"])
        bt = compute_backtest(candles, c["liquidity_usd"], eff / 10_000.0, deposit_usd)
        w7, w30 = bt["windows"].get("7"), bt["windows"].get("30")
        rows.append({
            "address": c["address"], "name": c["name"], "dex": c["dex"], "selected": c["address"] == pool_address,
            "fee_bps": eff, "fee_note": why,
            "liquidity_usd": round(c["liquidity_usd"], 2), "volume_24h_usd": round(c["volume_24h_usd"], 2),
            "net_7d_pct": w7["net_pct"] if w7 else None, "net_30d_pct": w30["net_pct"] if w30 else None,
            "fees_apr_30d_pct": w30["fees_apr_pct"] if w30 else (w7["fees_apr_pct"] if w7 else None),
            "apr_quality": (bt.get("apr_quality") or {}).get("flag", "LIMITED_HISTORY"),
            "days_available": bt["days_available"],
        })
    rank_key = lambda r: (r["net_30d_pct"] if r["net_30d_pct"] is not None else (r["net_7d_pct"] if r["net_7d_pct"] is not None else -1e9))
    rows.sort(key=rank_key, reverse=True)
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    api_calls.append({"id": "c10", "tool": "get_pool_ohlcv_daily", "method": "GET",
                      "path": "/onchain/networks/solana/pools/{pool}/ohlcv/day (one call per compared pool)", "status": 200,
                      "latency_ms": 0, "summary": f"Backtested {len(rows)} pools for the same pair", "sample": []})
    payload = {
        "ok": True, "attribution": ATTRIBUTION, "scanned_at": _utc_now_iso(),
        "pair": rows[0]["name"] if rows else None, "fee_bps_requested": fee_bps, "deposit_usd": deposit_usd,
        "pools": rows,
        "note": "CoinGecko returns no per-pool fee, so each pool uses an assumed fee tier (shown per row; pick a tier above to apply one fee to all). Pools are matched by exact token mint, so look-alike tokens are excluded. IL is nearly identical across pools of one pair, so the ranking is driven by assumed fee x volume per dollar of liquidity.",
        "api_calls": api_calls,
    }
    _PAIR_CACHE[ck] = {"ts": time.time(), "payload": payload}
    return payload
