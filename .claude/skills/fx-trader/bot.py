"""fx bot: trades the session opening-range breakout by itself, in real time, on an MT5 DEMO account.

  python bot.py start [--dry-run]       switch ON and run in the background (no window)
  python bot.py stop [--close-all]      switch OFF (and close the bot's open trades)
  python bot.py status                  ON/OFF, heartbeat, today's P/L, open trades, last log lines
  python bot.py log [-n 60]             the bot's log
  python bot.py run [--dry-run] [--once] [--now "YYYY-MM-DD HH:MM"]   foreground (tests, debugging)

Switching it ON is the user's authorisation for the bot to place trades by
itself inside the limits in fx/config.json. Every loop (every 20 s):
  1. Stops if switched OFF, or if the MT5 account is not a DEMO account.
  2. Records trades closed by stop-loss / take-profit (daily P/L).
  3. Closes its own trades at flat_by (16:50 NY), before the rollover and
     an hour before the Friday close.
  4. In the London and New York sessions (entry_sessions), for each pair:
     waits for the first 30 minutes' range, then on the first 5-minute bar
     that CLOSES outside it (fresh: within 10 min) it plans the trade (stop
     at the range midpoint, target 2R), skips it if the same rule LOST
     money on that pair over the last 60 days, sizes it to risk_per_trade_pct,
     runs every /fx-risk check (daily loss limit, trades per day, spread,
     high-impact news, sessions...) and sends it to MT5 with SL and TP.
     One trade per pair per session.
MT5 must stay open with Algo Trading ON (that button is also an emergency
stop: when it is off, MT5 rejects every order). The PC must stay awake.
"""

import argparse
import os
import subprocess
import sys
import time
import traceback
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxcore as fx  # noqa: E402
import entry as entrymod  # noqa: E402
import plan as planmod  # noqa: E402
import size as sizemod  # noqa: E402
import risk as riskmod  # noqa: E402
import news as newsmod  # noqa: E402
import replay as replaymod  # noqa: E402
import broker  # noqa: E402

BOT_DEFAULTS = {
    "bot_interval_sec": 20,
    "bot_range_minutes": 30,
    "bot_max_signal_age_min": 10,
    "bot_stop_mode": "mid",
    "bot_target": "2R",
    "bot_history_filter": True,
    "bot_min_history_trades": 10,
    "bot_min_history_r": 0.0,
}
RETRYABLE = ("spread", "high-impact news", "rollover")


def bpath(name):
    return fx.path("bot", name)


def log(msg, now=None):
    now = now or fx.now_utc()
    line = "%s  %s" % (fx.ny(now).strftime("%Y-%m-%d %H:%M:%S NY"), msg)
    os.makedirs(fx.path("bot"), exist_ok=True)
    with open(bpath("bot.log"), "a", encoding="utf-8") as fh:
        fh.write(line + "\n")
    try:
        print(line, flush=True)
    except (OSError, ValueError):
        pass


def control():
    return fx.load_json(bpath("control.json"), {"on": False}) or {"on": False}


def set_control(**kw):
    c = control()
    c.update(kw)
    c["changed"] = fx.now_utc().isoformat()
    fx.save_json(bpath("control.json"), c)


def load_state():
    return fx.load_json(bpath("state.json"), {"done": {}}) or {"done": {}}


def bot_cfg():
    cfg = dict(BOT_DEFAULTS)
    cfg.update(fx.load_config())
    cfg["data_source"] = "mt5"
    return cfg


def pid_alive(pid):
    """Ask Windows directly. Running tasklist from a windowless process flashes a console."""
    if not pid:
        return False
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.OpenProcess.restype = wintypes.HANDLE
    k.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    h = k.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    try:
        code = wintypes.DWORD()
        return bool(k.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
    finally:
        k.CloseHandle(h)

# ---------------------------------------------------------------- one loop

class Ctx:
    """Prices for the loop: live MT5, or replayed from bars when --now is given."""

    def __init__(self, cfg, now, replay):
        self.cfg, self.now, self.replay = cfg, now, replay
        self._bars = {}

    def bars(self, pair, count=600):
        k = (pair, count)
        if k not in self._bars:
            self._bars[k] = fx.mt5_bars(self.cfg, pair, "5m", count)
        return self._bars[k]

    def quote(self, pair):
        if not self.replay:
            return fx.quote(pair, "mt5", self.cfg)
        b = [x for x in self.bars(pair) if x["t"] + 300 <= self.now.timestamp()]
        sp = fx.spread_guess(self.cfg, pair) * fx.pip_size(pair)
        c = b[-1]["c"]
        return {"bid": c - sp / 2, "ask": c + sp / 2, "mid": c, "spread_pips": fx.spread_guess(self.cfg, pair),
                "time": b[-1]["t"], "source": "mt5"}


def bot_positions(mt5, cfg):
    return [p for p in (mt5.positions_get() or []) if p.magic == int(cfg["mt5_magic"])]


def must_flatten(cfg, now):
    t = fx.ny(now)
    fh, fm = (int(v) for v in cfg["flat_by"].split(":"))
    if (t.hour, t.minute) >= (fh, fm) and t.hour < 17:
        return "flat-by %s NY" % cfg["flat_by"]
    if fx.market_open(now) and fx.minutes_to_week_close(now) < 60:
        return "an hour before the Friday close"
    return None


def refresh_calendar(state, now):
    last = state.get("calendar_at")
    if last and now - datetime.fromisoformat(last) < timedelta(minutes=60):
        return
    try:
        ev = newsmod.parse_events(newsmod.fetch_calendar())
        fx.save_json(fx.path("state", "calendar.json"), {"fetched": now.isoformat(), "events": ev})
        state["calendar_at"] = now.isoformat()
    except fx.DataError as e:
        log("calendar refresh failed (%s); news filter uses the last saved copy" % e, now)



def agent(state, pair, key, status, msg, now, **data):
    """What each agent is doing right now, for the dashboard. status: ok | wait | go | block | off | error."""
    state.setdefault("agents", {}).setdefault(pair, {})[key] = {
        "status": status, "msg": msg, "t": now.isoformat(), "data": data}


def next_events(events, pair, now, hours=24, impacts=("High",)):
    ccys = newsmod.currencies_for([pair])
    out = []
    for e in events:
        t = datetime.fromisoformat(e["time"])
        if e["currency"] in ccys and e["impact"] in impacts and now - timedelta(minutes=30) <= t <= now + timedelta(hours=hours):
            out.append(e)
    return out


def try_pair(pair, session, ctx, cfg, state, acc, stats, events, dry):
    now = ctx.now
    day = fx.trading_day(now)
    key = "%s|%s|%s" % (day, session, pair)

    def ag(k, st, msg, **d):
        agent(state, pair, k, st, msg, now, **d)

    b = ctx.bars(pair)
    r = entrymod.evaluate(pair, b, session, int(cfg["bot_range_minutes"]), "both", None, now, cfg["flat_by"])
    rng = r.get("range")
    rd = {"session": session}
    if rng:
        rd.update(high=fx.rnd(pair, rng["high"]), low=fx.rnd(pair, rng["low"]), mid=fx.rnd(pair, rng["mid"]),
                  start=rng["start"], end=rng["end"])
    state.setdefault("ranges", {})[pair] = rd
    if key in state["done"]:
        ag("escaner", "off", "Sesión %s ya decidida: %s" % (session, state["done"][key]), **rd)
        return
    if pair in stats["open_pairs"]:
        ag("escaner", "off", "Ya hay una operación abierta en %s: no busca otra" % pair, **rd)
        return
    if r["state"] == "forming":
        ag("escaner", "wait", "Midiendo el rango de apertura de %s (primeros %s min)" % (session, cfg["bot_range_minutes"]), **rd)
        return
    if r["state"] == "waiting":
        ag("escaner", "wait", r["msg"].replace("Waiting.", "Esperando ruptura.").replace("pips below the long trigger",
           "pips para la señal de compra en").replace("pips above the short trigger", "pips para la señal de venta en"), **rd)
        return
    if r["state"] in ("closed", "expired"):
        if r["state"] == "expired":
            state["done"][key] = "expired"
        ag("escaner", "off", "Sin ruptura en la sesión %s" % session, **rd)
        return
    trig_end = datetime.fromisoformat(r["time"])
    age = (now - trig_end).total_seconds() / 60.0
    side = r["side"]
    side_es = "COMPRA" if side == "long" else "VENTA"
    if age > float(cfg["bot_max_signal_age_min"]):
        state["done"][key] = "señal vieja (%.0f min)" % age
        ag("escaner", "off", "Ruptura de %s a las %s, hace %.0f min: demasiado tarde, no la persigue" % (
            side_es, fx.fmt_ny(trig_end), age), **rd)
        log("%s %s: breakout %s at %s is %.0f min old, not chasing it" % (pair, session, side, fx.fmt_ny(trig_end), age), now)
        return
    ag("escaner", "go", "¡SEÑAL de %s! Vela cerró en %s fuera del rango (%s)" % (
        side_es, fx.rnd(pair, r["price"]), fx.fmt_ny(trig_end)), side=side, price=r["price"], **rd)
    q = ctx.quote(pair)
    entry = q["ask"] if side == "long" else q["bid"]
    try:
        p = planmod.make_plan(pair, side, entry, cfg["bot_stop_mode"], cfg["bot_target"], q["spread_pips"], rng)
    except ValueError as e:
        state["done"][key] = "plan rechazado"
        ag("plan", "block", "Plan rechazado: %s" % e)
        log("%s %s %s: no trade, %s" % (pair, session, side, e), now)
        return
    p["flat_by"] = cfg["flat_by"]
    ag("plan", "ok", "%s a %s · stop %s (%s pips) · objetivo %s (%s pips) · %sR" % (
        side_es, p["entry"], p["stop"], p["stop_pips"], p["target"], p["target_pips"], p["reward_risk"]),
       entry=p["entry"], stop=p["stop"], target=p["target"], side=side)
    if cfg.get("bot_history_filter"):
        ag("historial", "wait", "Revisando cómo le fue a esta regla en %s los últimos 60 días..." % pair)
        hb = ctx.bars(pair, fx.TF_BARS["5m"])
        hist = [h for h in replaymod.history(pair, hb, p, session, int(cfg["bot_range_minutes"]), cfg["flat_by"],
                                              q["spread_pips"]) if h["date"] < fx.ny(now).date().isoformat()]
        n = len(hist)
        avg = (sum(h["r"] for h in hist) / n) if n else 0.0
        wins = sum(1 for h in hist if h["outcome"] == "target")
        hd = {"trades": n, "avg_r": round(avg, 2), "wins": wins, "last": hist[-10:]}
        if n < int(cfg["bot_min_history_trades"]):
            state["done"][key] = "filtro histórico (pocas operaciones)"
            ag("historial", "block", "Solo %d operaciones pasadas de esta regla (necesita %s): sin evidencia, NO entra" % (
                n, cfg["bot_min_history_trades"]), **hd)
            log("%s %s %s: skipped, only %d past trades of this rule on %s (need %s) - no evidence of an edge" % (
                pair, session, side, n, pair, cfg["bot_min_history_trades"]), now)
            return
        if avg <= float(cfg["bot_min_history_r"]):
            state["done"][key] = "filtro histórico (perdió)"
            ag("historial", "block", "Esta regla PERDIÓ en %s: %d operaciones, %d ganadas, promedio %+.2fR. NO entra" % (
                pair, n, wins, avg), **hd)
            log("%s %s %s: skipped, this rule lost on %s lately (%d trades, avg %+.2fR)" % (pair, session, side, pair, n, avg), now)
            return
        ag("historial", "ok", "Regla ganadora en %s: %d operaciones, %d ganadas, promedio %+.2fR" % (pair, n, wins, avg), **hd)
        p["history"] = {"trades": n, "avg_r": round(avg, 2)}
    pv = fx.pip_value(pair, q["mid"], "mt5", cfg)
    mpl = fx.margin_per_lot(pair, q["mid"], "mt5", cfg)
    res = sizemod.compute(cfg, p, acc.balance, q["mid"], pv, mpl)
    if res.get("refused"):
        state["done"][key] = "tamaño rechazado"
        ag("tamano", "block", "Rechazado: %s" % res["refused"])
        log("%s %s %s: no trade, %s" % (pair, session, side, res["refused"]), now)
        return
    order = sizemod.build_order(cfg, p, res, q["mid"])
    ag("tamano", "ok", "%.2f lotes · pierde %.2f %s si toca el stop · gana %.2f %s en el objetivo · decidido por: %s" % (
        order["lots"], order["max_loss"], fx.acct(cfg), order["reward_at_target"], fx.acct(cfg), res["decided_by"]))
    rctx = {"now": now, "balance": acc.balance, "quote": q, "pip_value": pv, "margin_per_lot": mpl, "stats": stats,
            "events": newsmod.events_near(events, pair, now, int(cfg["avoid_news_minutes"]), cfg["news_impact"])}
    reasons = riskmod.check_order(order, cfg, rctx)
    if reasons:
        if all(any(w in x for w in RETRYABLE) for x in reasons):
            ag("riesgo", "wait", "Esperando: " + "; ".join(reasons), reasons=reasons)
            if state.get("last_block", {}).get(key) != reasons:
                log("%s %s %s: waiting, %s" % (pair, session, side, "; ".join(reasons)), now)
                state.setdefault("last_block", {})[key] = reasons
            return
        state["done"][key] = "riesgo BLOQUEÓ"
        ag("riesgo", "block", "BLOQUEADO: " + "; ".join(reasons), reasons=reasons)
        log("%s %s %s: BLOCK, %s" % (pair, session, side, "; ".join(reasons)), now)
        return
    ag("riesgo", "ok", "PASA todos los controles (límite diario, spread, noticias, sesión, margen)")
    desc = "%s %.2f %s @~%s SL %s TP %s (risk %.2f %s, hist %s)" % (
        order["side"].upper(), order["lots"], pair, fx.rnd(pair, entry), order["sl"], order["tp"],
        order["max_loss"], fx.acct(cfg), p.get("history", "-"))
    if dry:
        state["done"][key] = "simulación"
        ag("broker", "go", "SIMULACIÓN: habría enviado %s %.2f lotes a MT5 (no se mandó nada)" % (side_es, order["lots"]))
        log("DRY-RUN would place: " + desc, now)
        return
    ag("broker", "wait", "Enviando %s %.2f lotes a MT5..." % (side_es, order["lots"]))
    ok, msg = broker.execute(order, cfg, now, comment="fx-bot")
    state["done"][key] = "orden enviada" if ok else "orden fallida"
    ag("broker", "go" if ok else "error", ("ORDEN COLOCADA: " if ok else "FALLÓ: ") + msg)
    log(("TRADE " if ok else "FAILED ") + desc + " -> " + msg, now)


def describe_clock(now):
    if not fx.market_open(now):
        return "off", "Mercado CERRADO (fin de semana). Abre %s" % fx.fmt_ny(fx.next_open(now))
    act = fx.active_sessions(now)
    t = fx.ny(now)
    extra = ""
    if fx.near_rollover(now):
        extra = " · ROLLOVER: spreads altos"
    return "ok", "Abierto · %s · sesiones: %s%s" % (t.strftime("%H:%M NY"), ", ".join(act) or "ninguna", extra)


def loop_once(cfg, now, state, dry, replay=False):
    focus = cfg["pairs"]
    mt5 = fx.mt5_connect(cfg)
    acc, demo = broker.account_or_die(mt5, cfg)  # SystemExit on a real account
    cfg["account_currency"], cfg["leverage"] = acc.currency, acc.leverage
    ti = mt5.terminal_info()
    algo = bool(ti and ti.trade_allowed)
    cst, cmsg = describe_clock(now)
    for pair in focus:
        agent(state, pair, "mt5", "ok" if algo else "block",
              "Cuenta DEMO %s (%s) · saldo %.2f · equity %.2f %s · Algo Trading %s" % (
                  acc.login, acc.server, acc.balance, acc.equity, acc.currency, "ENCENDIDO" if algo else "APAGADO"),
              now, balance=acc.balance, equity=acc.equity, currency=acc.currency)
        agent(state, pair, "reloj", cst, cmsg, now, sessions=fx.active_sessions(now))
    if not replay:
        broker.cmd_sync(cfg, now, out=lambda m: log("sync: " + m.strip(), now) if "closed at" in m else None)
    day = fx.trading_day(now)
    st = riskmod.day_stats(broker.load_log(), day)
    positions = bot_positions(mt5, cfg)
    for pair in focus:
        sym = fx.mt5_symbol(cfg, pair)
        mine = [p for p in positions if p.symbol == sym]
        if mine:
            p = mine[0]
            agent(state, pair, "vigilante", "go", "Vigilando %s %.2f lotes desde %s · ahora %s · P/L %.2f %s · SL %s TP %s" % (
                "COMPRA" if p.type == mt5.POSITION_TYPE_BUY else "VENTA", p.volume, p.price_open, p.price_current,
                p.profit, acc.currency, p.sl, p.tp), now, open=p.price_open, sl=p.sl, tp=p.tp, profit=p.profit,
                side="long" if p.type == mt5.POSITION_TYPE_BUY else "short")
        else:
            agent(state, pair, "vigilante", "off", "Sin operaciones abiertas · cierre obligatorio a las %s NY" % cfg["flat_by"], now)
    if not replay:
        why = must_flatten(cfg, now)
        if why:
            for p in positions:
                ok, msg = broker.close_position(cfg, p.ticket, "fx-bot flat")
                log("closing for %s: %s" % (why, msg), now)
            for pair in focus:
                agent(state, pair, "vigilante", "wait", "Hora de cierre (%s): sin nuevas entradas" % why, now)
            return "flat"
    if not fx.market_open(now):
        return "closed"
    if not replay and not algo:
        if state.get("algo_off_logged") != day:
            log("Algo Trading is OFF in MT5: not trading until it is switched on", now)
            state["algo_off_logged"] = day
        return "algo off"
    if not replay:
        refresh_calendar(state, now)
    events = (fx.load_json(fx.path("state", "calendar.json"), {}) or {}).get("events", [])
    for pair in focus:
        up = next_events(events, pair, now)
        if up:
            e = up[0]
            t = datetime.fromisoformat(e["time"])
            mins = (t - now).total_seconds() / 60
            near = abs(mins) <= int(cfg["avoid_news_minutes"])
            agent(state, pair, "noticias", "block" if near else "wait",
                  "%s %s %s (%s): %s" % ("BLOQUEA ENTRADAS ·" if near else "Próxima noticia fuerte:", e["currency"],
                                         e["title"], fx.fmt_ny(t), "en %.0f min" % mins if mins > 0 else "hace %.0f min" % -mins),
                  now, events=up[:5])
        else:
            agent(state, pair, "noticias", "ok", "Sin noticias de alto impacto (USD) en las próximas 24 h", now)
    sessions = [s for s in fx.active_sessions(now) if s in cfg["entry_sessions"]]
    if not sessions:
        for pair in focus:
            agent(state, pair, "escaner", "off", "Fuera de las sesiones de entrada (%s)" % " y ".join(cfg["entry_sessions"]), now)
        return "outside sessions"
    day_cap = acc.balance * float(cfg["daily_loss_limit_pct"]) / 100.0
    for pair in focus:
        agent(state, pair, "riesgo", "ok" if max(0.0, -st["realized"]) < day_cap else "block",
              "Hoy: %d/%s operaciones · resultado %.2f · límite de pérdida %.2f %s" % (
                  st["trades"], (cfg["max_trades_per_day"] or "sin limite"), st["realized"], day_cap, acc.currency), now)
    if max(0.0, -st["realized"]) >= day_cap:
        if state.get("limit_logged") != day:
            log("daily loss limit reached (%.2f %s): no new trades today" % (-st["realized"], acc.currency), now)
            state["limit_logged"] = day
        return "daily limit"
    ctx = Ctx(cfg, now, replay)
    for session in sessions:
        for pair in focus:
            if pair in cfg.get("blocked_pairs", []):
                continue
            try:
                try_pair(pair, session, ctx, cfg, state, acc, st, events, dry)
            except fx.DataError as e:
                agent(state, pair, "escaner", "error", "Error de datos: %s" % e, now)
                log("%s: data error %s" % (pair, e), now)
            st = riskmod.day_stats(broker.load_log(), day)
    state["done"] = {k: v for k, v in state["done"].items() if k.startswith(day)}
    return "trading %s" % ",".join(sessions)


def cmd_run(args):
    cfg = bot_cfg()
    replay = bool(args.now)
    dry = args.dry_run or replay
    state = load_state()
    log("bot %s (%s)%s" % ("started" if not args.once else "single pass", "DRY-RUN, no orders" if dry else "LIVE on demo",
                          " replaying %s" % args.now if replay else ""))
    while True:
        if not args.once and not control().get("on"):
            c = control()
            if c.get("close_all"):
                try:
                    mt5 = fx.mt5_connect(cfg)
                    for p in bot_positions(mt5, cfg):
                        log("stop: " + broker.close_position(cfg, p.ticket, "fx-bot stop")[1])
                except (fx.DataError, SystemExit) as e:
                    log("stop: could not close positions: %s" % e)
            log("bot stopped (switched OFF)")
            break
        now = fx.now_utc(args.now)
        try:
            cfg = bot_cfg()
            status = loop_once(cfg, now, state, dry, replay)
        except SystemExit as e:
            log("STOPPING: %s" % e, now)
            set_control(on=False)
            break
        except fx.DataError as e:
            status = "MT5 problem: %s" % e
            log(status, now)
            fx._mt5 = None
        except Exception as e:  # keep the bot alive, but say what happened
            status = "error: %s" % e
            log("ERROR %s\n%s" % (e, traceback.format_exc(limit=3)), now)
        state["heartbeat"] = fx.now_utc().isoformat()
        state["status"] = status
        state["pid"] = os.getpid()
        state["dry_run"] = dry
        fx.save_json(bpath("state.json"), state)
        if args.once:
            break
        time.sleep(int(cfg.get("bot_interval_sec", 20)))
    return 0


def cmd_start(args):
    cfg = bot_cfg()
    try:
        mt5 = fx.mt5_connect(cfg)
        acc, demo = broker.account_or_die(mt5, cfg)
    except (fx.DataError, SystemExit) as e:
        print("Not started: %s" % e)
        return 1
    st = load_state()
    if control().get("on") and pid_alive(st.get("pid")):
        print("The bot is already ON (pid %s, %s)." % (st.get("pid"), st.get("status")))
        return 0
    set_control(on=True, close_all=False)
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    exe = pyw if os.path.isfile(pyw) else sys.executable
    cmd = [exe, os.path.abspath(__file__), "run"] + (["--dry-run"] if args.dry_run else [])
    env = dict(os.environ, FX_DIR=os.path.abspath(fx.FX_DIR))
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    p = subprocess.Popen(cmd, cwd=os.getcwd(), env=env, creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("Bot ON (pid %d) on DEMO account %s (%s), %s." % (p.pid, acc.login, acc.server,
                                                             "DRY-RUN: logs signals, places nothing" if args.dry_run
                                                             else "it will place trades by itself"))
    print("Risk %s%% per trade, daily loss limit %s%%, max %s trades/day, sessions %s, flat by %s NY." % (
        cfg["risk_per_trade_pct"], cfg["daily_loss_limit_pct"], (cfg["max_trades_per_day"] or "sin limite"),
        "+".join(cfg["entry_sessions"]), cfg["flat_by"]))
    print("Stop it with: bot.py stop   (or press Algo Trading in MT5 to block all orders at once)")
    return 0


def cmd_stop(args):
    set_control(on=False, close_all=bool(args.close_all))
    st = load_state()
    alive = pid_alive(st.get("pid"))
    print("Bot switched OFF%s. %s" % (" and told to close its trades" if args.close_all else "",
                                      "It stops within %ss." % bot_cfg()["bot_interval_sec"] if alive else "It was not running."))
    if args.close_all and not alive:
        cfg = bot_cfg()
        try:
            mt5 = fx.mt5_connect(cfg)
            for p in bot_positions(mt5, cfg):
                print("  " + broker.close_position(cfg, p.ticket, "fx-bot stop")[1])
        except (fx.DataError, SystemExit) as e:
            print("  could not close positions: %s" % e)
    if not args.close_all:
        print("Open trades keep their stop-loss and take-profit at the broker.")
    return 0


def cmd_status(args):
    c, st = control(), load_state()
    alive = pid_alive(st.get("pid"))
    hb = st.get("heartbeat")
    age = (fx.now_utc() - datetime.fromisoformat(hb)).total_seconds() if hb else None
    state = "ON" if c.get("on") and alive else ("OFF" if not c.get("on") else "ON but NOT RUNNING (start it again)")
    print("Bot: %s%s" % (state, "  [DRY-RUN]" if st.get("dry_run") and alive else ""))
    if hb:
        print("  last heartbeat %.0f s ago, status: %s" % (age, st.get("status")))
    cfg = bot_cfg()
    now = fx.now_utc()
    day = fx.trading_day(now)
    s = riskmod.day_stats(broker.load_log(), day)
    print("  today (%s): realised %.2f, open risk %.2f, trades %d/%s" % (
        day, s["realized"], s["open_risk"], s["trades"], (cfg["max_trades_per_day"] or "sin limite")))
    try:
        mt5 = fx.mt5_connect(cfg)
        acc = mt5.account_info()
        print("  account %s [%s] balance %.2f equity %.2f %s" % (
            acc.login, "DEMO" if acc.trade_mode == mt5.ACCOUNT_TRADE_MODE_DEMO else "REAL", acc.balance, acc.equity,
            acc.currency))
        for p in bot_positions(mt5, cfg):
            print("  open: %s %.2f %s at %s  SL %s TP %s  P/L %.2f" % (
                "BUY" if p.type == mt5.POSITION_TYPE_BUY else "SELL", p.volume, p.symbol, p.price_open, p.sl, p.tp,
                p.profit))
    except fx.DataError as e:
        print("  MT5: %s" % e)
    lines = []
    if os.path.isfile(bpath("bot.log")):
        with open(bpath("bot.log"), encoding="utf-8") as fh:
            lines = fh.readlines()[-8:]
    for ln in lines:
        print("  | " + ln.rstrip())
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("--dry-run", action="store_true")
    s = sub.add_parser("stop")
    s.add_argument("--close-all", action="store_true")
    sub.add_parser("status")
    s = sub.add_parser("log")
    s.add_argument("-n", type=int, default=60)
    s = sub.add_parser("run")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--once", action="store_true")
    s.add_argument("--now")
    args = ap.parse_args(argv)
    if args.cmd == "start":
        return cmd_start(args)
    if args.cmd == "stop":
        return cmd_stop(args)
    if args.cmd == "status":
        return cmd_status(args)
    if args.cmd == "log":
        if os.path.isfile(bpath("bot.log")):
            with open(bpath("bot.log"), encoding="utf-8") as fh:
                for ln in fh.readlines()[-args.n:]:
                    print(ln.rstrip())
        else:
            print("No log yet.")
        return 0
    return cmd_run(args)


if __name__ == "__main__":
    sys.exit(main())
