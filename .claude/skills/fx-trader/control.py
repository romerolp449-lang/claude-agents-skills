"""fx control: PRENDER TODO / APAGAR TODO.

  python control.py up   [--mode demo|sim|ask]   MT5 (opens it if closed) + bot + dashboard + browser
  python control.py down [--close ask|yes|no]    bot OFF + dashboard OFF (MT5 stays open)

Run from the working folder (C:\\Users\\Leo\\forex-trading).
"""

import argparse
import glob
import os
import subprocess
import sys
import time
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fxcore as fx  # noqa: E402
import bot  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = 8765


def ask(prompt, choices, default, timeout=15):
    """One key from `choices`, `default` after `timeout` seconds (Windows console)."""
    try:
        import msvcrt
    except ImportError:
        return default
    print("%s [%s] (en %ds se elige %s): " % (prompt, "/".join(choices), timeout, default.upper()), end="", flush=True)
    end = time.time() + timeout
    while time.time() < end:
        if msvcrt.kbhit():
            c = msvcrt.getwch().lower()
            if c in choices:
                print(c.upper())
                return c
        time.sleep(0.05)
    print(default.upper())
    return default


def mt5_running():
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq terminal64.exe", "/NH"], capture_output=True, text=True, creationflags=0x08000000).stdout
    return "terminal64.exe" in out


def find_mt5(cfg):
    if cfg.get("mt5_path") and os.path.isfile(cfg["mt5_path"]):
        return cfg["mt5_path"]
    for pat in (r"C:\Program Files\MetaTrader 5\terminal64.exe", r"C:\Program Files\*\terminal64.exe",
                r"C:\Program Files (x86)\*\terminal64.exe"):
        hits = glob.glob(pat)
        if hits:
            return hits[0]
    return None


def detached(cmd):
    flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    env = dict(os.environ, FX_DIR=os.path.abspath(fx.FX_DIR))
    return subprocess.Popen(cmd, cwd=os.getcwd(), env=env, creationflags=flags, close_fds=True,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def pythonw():
    p = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return p if os.path.isfile(p) else sys.executable


def dashboard_alive():
    d = fx.load_json(bot.bpath("dashboard.json"), {}) or {}
    return d if d.get("pid") and bot.pid_alive(d["pid"]) else None


def up(args):
    cfg = bot.bot_cfg()
    print("=" * 62)
    print("  PRENDER TODO  ·  Bot del oro (XAUUSD)  ·  cuenta DEMO")
    print("=" * 62)
    # 1. MetaTrader 5
    if mt5_running():
        print("[1/4] MetaTrader 5 ya está abierto.")
    else:
        path = find_mt5(cfg)
        if not path:
            print("[1/4] No encuentro MetaTrader 5 instalado. Instálalo y vuelve a intentar.")
            return 1
        print("[1/4] Abriendo MetaTrader 5 (%s)..." % path)
        subprocess.Popen([path], close_fds=True)
    print("      Conectando con tu cuenta", end="", flush=True)
    acc = None
    for _ in range(45):
        try:
            fx._mt5 = None
            mt5 = fx.mt5_connect(cfg)
            acc = mt5.account_info()
            if acc:
                break
        except fx.DataError:
            pass
        print(".", end="", flush=True)
        time.sleep(2)
    print()
    if not acc:
        print("      MT5 abierto pero sin cuenta: inicia sesión en tu cuenta DEMO dentro de MT5 y vuelve a ejecutar.")
        return 1
    if acc.trade_mode != mt5.ACCOUNT_TRADE_MODE_DEMO:
        print("      ALTO: la cuenta %s NO es demo. El bot solo opera en demo." % acc.login)
        return 1
    ti = mt5.terminal_info()
    print("      Cuenta DEMO %s (%s) · %s %.2f" % (acc.login, acc.server, acc.currency, acc.balance))
    if not (ti and ti.trade_allowed):
        print("      AVISO: el botón 'Algo Trading' de MT5 está APAGADO. Préndelo (verde) o el bot no podrá operar.")
    # 2. mode
    mode = args.mode
    if mode == "ask":
        print()
        print("[2/4] ¿Cómo quieres prender el bot?")
        print("      D = operar en la cuenta DEMO (manda órdenes de verdad a la demo)")
        print("      S = simulación (analiza en vivo, NO manda órdenes)")
        mode = "demo" if ask("      Elige", ["d", "s"], "s") == "d" else "sim"
    print("[2/4] Modo: %s" % ("OPERAR EN DEMO" if mode == "demo" else "SIMULACIÓN (sin órdenes)"))
    # 3. bot
    st = bot.load_state()
    if bot.control().get("on") and bot.pid_alive(st.get("pid")):
        if bool(st.get("dry_run")) != (mode == "sim"):
            print("[3/4] El bot ya estaba prendido en otro modo: lo reinicio...")
            bot.set_control(on=False)
            for _ in range(30):
                if not bot.pid_alive(st.get("pid")):
                    break
                time.sleep(1)
        else:
            print("[3/4] El bot ya estaba prendido.")
            mode = None
    if mode:
        print("[3/4] Prendiendo el bot...")
        bot.cmd_start(argparse.Namespace(dry_run=(mode == "sim")))
    # 4. dashboard
    url = "http://127.0.0.1:%d/" % PORT
    if dashboard_alive():
        print("[4/4] El dashboard ya estaba prendido: abriéndolo...")
        webbrowser.open(url)
    else:
        print("[4/4] Prendiendo el dashboard...")
        detached([pythonw(), os.path.join(HERE, "dashboard.py"), "--port", str(PORT)]
                 + (["--no-browser"] if os.environ.get("FX_NO_BROWSER") else []))
        time.sleep(2)
    print()
    print("LISTO. Dashboard: %s" % url)
    print("Para apagar todo: APAGAR TODO.exe (o el botón Algo Trading de MT5 como freno de emergencia).")
    return 0


def down(args):
    print("=" * 62)
    print("  APAGAR TODO  ·  Bot del oro")
    print("=" * 62)
    close = args.close
    if close == "ask":
        close = "yes" if ask("¿Cerrar también las operaciones abiertas del bot? S=sí, N=no", ["s", "n"], "n") == "s" else "no"
    bot.cmd_stop(argparse.Namespace(close_all=(close == "yes")))
    st = bot.load_state()
    for _ in range(30):
        if not bot.pid_alive(st.get("pid")):
            break
        time.sleep(1)
    print("Bot: %s" % ("apagado" if not bot.pid_alive(st.get("pid")) else "todavía cerrándose (se detiene solo en segundos)"))
    d = dashboard_alive()
    if d:
        subprocess.run(["taskkill", "/PID", str(d["pid"]), "/F"], capture_output=True, creationflags=0x08000000)
        print("Dashboard: apagado")
    else:
        print("Dashboard: ya estaba apagado")
    print("MetaTrader 5 queda abierto (ciérralo tú si quieres).")
    if close != "yes":
        print("Las operaciones abiertas, si hay, conservan su stop-loss y take-profit en el broker.")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    u = sub.add_parser("up")
    u.add_argument("--mode", default="ask", choices=["demo", "sim", "ask"])
    d = sub.add_parser("down")
    d.add_argument("--close", default="ask", choices=["ask", "yes", "no"])
    args = ap.parse_args(argv)
    return up(args) if args.cmd == "up" else down(args)


if __name__ == "__main__":
    sys.exit(main())
