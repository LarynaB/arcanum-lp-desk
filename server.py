"""
Standalone server for Arcanum LP & Execution Desk.
Serves index.html and the same /api/lpdesk/* routes the page calls, using desk_engine.py.
Run:  python server.py   then open http://localhost:8000
Data powered by CoinGecko API.
"""
import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

HERE = Path(__file__).resolve().parent
KEY_VARS = ("COINGECKO_ANALYSTPLAN_KEY", "COINGECKO_ANALYST_KEY", "COINGECKO_API_KEY", "CG_API_KEY")
ALLOWED_VARS = KEY_VARS + ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY")


def _load_dotenv() -> None:
    """Load only the variables this app uses from ./.env (real environment variables win). Values are never printed."""
    env_file = HERE / ".env"
    if not env_file.is_file():
        return
    for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k in ALLOWED_VARS and not os.getenv(k) and v and not v.lower().startswith("your_"):
            os.environ[k] = v


_load_dotenv()

MISSING_KEY = {
    "ok": False,
    "error": "missing_api_key",
    "message": "No CoinGecko API key found. Copy .env.example to .env, set COINGECKO_ANALYSTPLAN_KEY, then restart: python server.py",
}
BANNER = (
    '<div style="background:#7f1d1d;color:#fff;padding:12px 18px;font:600 14px -apple-system,Segoe UI,sans-serif;'
    'text-align:center;">No CoinGecko API key found. Copy <code>.env.example</code> to <code>.env</code>, set '
    '<code>COINGECKO_ANALYSTPLAN_KEY</code>, then restart <code>python server.py</code>.</div>'
)


def _real(val: str) -> bool:
    """True for a real-looking value (not empty, not the .env.example placeholder)."""
    val = (val or "").strip()
    return bool(val) and not val.lower().startswith("your_")


def has_key() -> bool:
    return any(_real(os.getenv(v, "")) for v in KEY_VARS)


def page() -> HTMLResponse:
    html = (HERE / "index.html").read_text(encoding="utf-8")
    if not has_key():
        html = html.replace("<body>", "<body>" + BANNER, 1)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


def missing() -> JSONResponse:
    return JSONResponse(MISSING_KEY, status_code=503)

from desk_engine import fetch_lp_pools, fetch_pool_ohlcv  # noqa: E402
from lp_backtest import fetch_lp_backtest, fetch_pair_comparison  # noqa: E402

app = FastAPI(title="Arcanum LP & Execution Desk", docs_url=None, redoc_url=None)


@app.get("/")
@app.get("/lpdesk")
async def index():
    return page()


@app.get("/overview")
async def overview():
    return RedirectResponse("/")


@app.get("/api/health")
async def health():
    return {"ok": True, "coingecko_key_configured": has_key()}


@app.get("/api/lpdesk/pools")
async def api_pools():
    if not has_key():
        return missing()
    return await fetch_lp_pools()


@app.get("/api/lpdesk/ohlcv")
async def api_ohlcv(pool_address: str):
    if not has_key():
        return missing()
    return await fetch_pool_ohlcv(pool_address=pool_address)


@app.get("/api/lpdesk/backtest")
async def api_backtest(pool_address: str, fee_bps: float = 0.0, deposit_usd: float = 10000.0):
    if not has_key():
        return missing()
    return await fetch_lp_backtest(pool_address=pool_address, fee_bps=fee_bps, deposit_usd=deposit_usd)


@app.get("/api/lpdesk/pair")
async def api_pair(pool_address: str, fee_bps: float = 0.0, deposit_usd: float = 10000.0):
    if not has_key():
        return missing()
    return await fetch_pair_comparison(pool_address=pool_address, fee_bps=fee_bps, deposit_usd=deposit_usd)


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    print(f"Arcanum LP & Execution Desk on http://localhost:{port}  (CoinGecko key configured: {has_key()})")
    uvicorn.run(app, host="127.0.0.1", port=port)
