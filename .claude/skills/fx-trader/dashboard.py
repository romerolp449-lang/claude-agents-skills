"""fx dashboard: a live page that shows what each agent of the bot is doing, the gold chart and the controls.

  python dashboard.py [--port 8765] [--no-browser]

Serves http://127.0.0.1:8765 (this PC only). Refreshes every 3 seconds from
fx/bot/state.json (written by the bot) and live MT5 prices.
"""

import argparse
import json
import os
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxcore as fx  # noqa: E402
import bot  # noqa: E402
import broker  # noqa: E402
import risk as riskmod  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
LOCK = threading.Lock()
_cache = {"t": 0, "market": None}

AGENTS = [
    ("reloj", "Reloj", "Mira la hora de Nueva York: si el mercado está abierto, qué sesión corre y si viene el rollover."),
    ("mt5", "Conexión MT5", "Habla con tu MetaTrader 5: confirma que es la cuenta DEMO, lee saldo y si Algo Trading está encendido."),
    ("noticias", "Noticias", "Lee el calendario económico y frena las entradas 30 min antes y después de noticias fuertes del dólar."),
    ("escaner", "Escáner / Entrada", "Mide el rango de los primeros 30 min de Londres y Nueva York y vigila cada vela de 5 min por una ruptura."),
    ("plan", "Plan", "Cuando hay señal: pone el stop en la mitad del rango y el objetivo a 2 veces el riesgo."),
    ("historial", "Máquina del tiempo", "Repite la misma regla en los últimos 60 días del oro: si perdió, no deja entrar."),
    ("tamano", "Tamaño", "Calcula los lotes para arriesgar solo el 1% del saldo, con el valor del pip de tu broker."),
    ("riesgo", "Riesgo", "Último filtro: límite de pérdida diaria, máximo de operaciones, spread, margen, horario."),
    ("broker", "Broker", "Envía la orden a MT5 con stop-loss y take-profit (o la simula)."),
    ("vigilante", "Vigilante", "Sigue la operación abierta y la cierra a las 16:50 NY o antes del cierre del viernes."),
]


def focus_pair(cfg):
    return (cfg.get("pairs") or ["XAUUSD"])[0]


def market(cfg, pair):
    """Live quote + last 5-minute bars, cached 3 s."""
    with LOCK:
        if time.time() - _cache["t"] < 3 and _cache["market"]:
            return _cache["market"]
        out = {"pair": pair}
        try:
            b = fx.mt5_bars(cfg, pair, "5m", 160)
            q = fx.quote(pair, "mt5", cfg)
            out.update(bars=b[-144:], quote=q, source="MT5")
        except Exception as e:  # MT5 closed: fall back to Yahoo
            fx._mt5 = None
            try:
                b = fx.yahoo_bars(pair, "5m", "5d")
                q = fx.quote(pair, "yahoo", cfg)
                out.update(bars=b[-144:], quote=q, source="Yahoo (MT5 no disponible: %s)" % e)
            except Exception as e2:
                out.update(error="Sin datos: %s / %s" % (e, e2))
        now = fx.now_utc()
        out["clock"] = {"ny": fx.ny(now).strftime("%a %d %b %H:%M:%S"), "open": fx.instrument_open(pair, now),
                        "sessions": fx.active_sessions(now)}
        _cache.update(t=time.time(), market=out)
        return out


def snapshot():
    cfg = bot.bot_cfg()
    pair = focus_pair(cfg)
    st = bot.load_state()
    ctl = bot.control()
    alive = bot.pid_alive(st.get("pid")) if st.get("pid") else False
    hb = st.get("heartbeat")
    age = (fx.now_utc() - datetime.fromisoformat(hb)).total_seconds() if hb else None
    day = fx.trading_day(fx.now_utc())
    stats = riskmod.day_stats(broker.load_log(), day)
    lines = []
    if os.path.isfile(bot.bpath("bot.log")):
        with open(bot.bpath("bot.log"), encoding="utf-8") as fh:
            lines = [ln.rstrip() for ln in fh.readlines()[-60:]]
    trades = [e for e in broker.load_log() if e.get("pair") == pair][-20:]
    return {
        "pair": pair,
        "bot": {"on": bool(ctl.get("on")), "alive": alive, "heartbeat_age": age, "status": st.get("status"),
                "dry_run": st.get("dry_run")},
        "agents": (st.get("agents") or {}).get(pair, {}),
        "agent_defs": AGENTS,
        "range": (st.get("ranges") or {}).get(pair),
        "today": stats,
        "rules": {k: cfg.get(k) for k in ("risk_per_trade_pct", "daily_loss_limit_pct", "max_trades_per_day",
                                          "entry_sessions", "flat_by", "bot_target", "bot_stop_mode")},
        "log": lines,
        "trades": trades,
        "market": market(cfg, pair),
        "server_time": fx.now_utc().isoformat(),
    }


def run_bot(args):
    exe = sys.executable
    p = subprocess.run([exe, os.path.join(HERE, "bot.py")] + args, capture_output=True, text=True, timeout=60, creationflags=0x08000000,
                       cwd=os.getcwd(), env=dict(os.environ, FX_DIR=os.path.abspath(fx.FX_DIR)))
    return (p.stdout + p.stderr).strip()


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            with open(os.path.join(HERE, "dashboard.html"), "rb") as fh:
                return self._send(200, fh.read(), "text/html")
        if self.path == "/api/state":
            try:
                return self._send(200, json.dumps(snapshot(), default=str))
            except Exception as e:
                return self._send(500, json.dumps({"error": str(e)}))
        return self._send(404, json.dumps({"error": "not found"}))

    def do_POST(self):
        # Only this page may press the buttons: a custom header cannot be sent cross-site without CORS.
        if self.headers.get("X-FX-Dashboard") != "1":
            return self._send(403, json.dumps({"error": "forbidden"}))
        if self.path == "/api/bot/start":
            out = run_bot(["start"])
        elif self.path == "/api/bot/dry":
            out = run_bot(["start", "--dry-run"])
        elif self.path == "/api/bot/stop":
            out = run_bot(["stop"])
        elif self.path == "/api/bot/stop-close":
            out = run_bot(["stop", "--close-all"])
        else:
            return self._send(404, json.dumps({"error": "not found"}))
        return self._send(200, json.dumps({"output": out}))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args(argv)
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), H)
    fx.save_json(bot.bpath("dashboard.json"), {"pid": os.getpid(), "port": args.port, "started": fx.now_utc().isoformat()})
    url = "http://127.0.0.1:%d/" % args.port
    print("Dashboard en %s (cierra esta ventana o usa APAGAR TODO para detenerlo)" % url, flush=True)
    if not args.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
