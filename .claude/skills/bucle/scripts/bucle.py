"""bucle: la libreta de errores, lecciones y dudas de cada proyecto. Solo usa la biblioteca estandar de Python.

  crear --nombre N --meta "..." [--proyecto RUTA] [--carpeta OTRA ...]   empieza (o cambia) la libreta de un proyecto
  inicio                         que recordar antes de trabajar (junta tambien lo que anotaron los ganchos)
  revision --nombre N --comando "..." [--carpeta RUTA]     agrega una revision automatica (pruebas, un script...)
  registro --archivo RUTA --patron "regex" [--fuente usuario]   vigila un archivo: el registro de un bot, o las notas del usuario
  revisar                        corre las revisiones y lee los registros; anota lo que falle
  error --tipo T --que "..." [--donde ..] [--evidencia ..] [--costo 1-5] [--igual-a E2] [--fuente usuario|claude|..]
  resuelto E2 --como "..." --prueba "..."                  no acepta un arreglo sin prueba
  confirmar E2                                             el usuario dijo que si quedo (los errores que marco el usuario)
  ignorar E2 --por "..."
  leccion --texto "Cuando.., haz.., porque.." --de E2 [--general]      y   retirar L3 --por "..."
  duda --pregunta "..." [--donde proyecto|fuentes|web|usuario]         y   respuesta D1 --texto "..." [--fuente ..]
  vuelta abrir | cerrar --resumen "..." [--medida 12.5]
  tablero [--abrir]              pagina con los errores por tipo, las lecciones y las dudas
  proyectos | ganchos poner|quitar|ver | gancho (lo llama Claude Code)

La libreta vive en <proyecto>/.bucle (nunca se sube a git). Los comandos de las revisiones se guardan fuera del proyecto,
en ~/.claude/bucle, para que una carpeta descargada no pueda meter comandos.
"""
import argparse
import datetime as dt
import difflib
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

AQUI = Path(__file__).resolve().parent
CASA = Path(os.environ.get("BUCLE_HOME") or Path.home() / ".claude" / "bucle")
AJUSTES = Path(os.environ.get("BUCLE_SETTINGS") or Path.home() / ".claude" / "settings.json")
TIPOS = {"entendimiento": "No entendí lo que pidió", "complicado": "Quedó más complicado de lo necesario", "resultado": "Funciona, pero el resultado es malo",
         "logica": "Cálculo o lógica mal", "datos": "Datos malos o que faltan", "falla": "Se cayó o no corre", "ambiente": "La computadora o un permiso no deja",
         "sin-comprobar": "Se dio por hecho sin comprobar"}
FIRME = 2                                                        # vueltas sin que vuelva el error para creerle a una leccion
ahora = lambda: dt.datetime.now().strftime("%Y-%m-%d %H:%M")


# ---- archivos

def lee(p, vacio):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return vacio
    except ValueError as e:
        raise SystemExit("No pude leer %s: %s. No lo toqué; revísalo antes de seguir." % (p, e))


def guarda(p, x):
    """Escribe completo o nada: si se corta a la mitad, queda el archivo anterior."""
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(x, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def lista_proyectos():
    return lee(CASA / "proyectos.json", {})


def dentro(hijo, padre):
    try:
        h, p = (os.path.normcase(os.path.abspath(str(x))) for x in (hijo, padre))
        return os.path.commonpath([h, p]) == p
    except ValueError:
        return False


def del_texto(texto, P):
    """Proyecto registrado cuya carpeta aparece escrita en un comando o en una ruta."""
    t = os.path.normcase(texto.replace("/", os.sep))
    hay = [(len(c), r) for r, v in P.items() for c in [r] + v.get("carpetas", []) if os.path.normcase(c) in t]
    return max(hay)[1] if hay else None


def de_carpeta(cwd, P):
    hay = [(len(c), r) for r, v in P.items() for c in [r] + v.get("carpetas", []) if dentro(cwd, c)]
    return max(hay)[1] if hay else None


def ultimo_usado(P, horas):
    if not P:
        return None
    r = max(P, key=lambda r: P[r].get("ultimo", ""))
    try:
        return r if (dt.datetime.now() - dt.datetime.strptime(P[r]["ultimo"], "%Y-%m-%d %H:%M")).total_seconds() < horas * 3600 else None
    except (KeyError, ValueError):
        return None


class Libreta:
    def __init__(self, ruta):
        self.ruta = str(Path(ruta).resolve())
        self.dir = Path(self.ruta) / ".bucle"
        self.f = self.dir / "bucle.json"
        self.x = lee(self.f, None)
        self.P = lista_proyectos()

    def existe(self):
        return self.x is not None

    def guarda(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        g = self.dir / ".gitignore"
        if not g.exists():
            g.write_text("*\n", encoding="utf-8")
        guarda(self.f, self.x)
        self.P = lista_proyectos()
        v = self.P.setdefault(self.ruta, {"carpetas": [], "revisiones": [], "registros": []})
        v["nombre"], v["ultimo"] = self.x["nombre"], ahora()
        guarda(CASA / "proyectos.json", self.P)

    @property
    def extra(self):
        return self.P.setdefault(self.ruta, {"carpetas": [], "revisiones": [], "registros": []})

    def busca(self, lista, id_):
        for e in self.x[lista]:
            if e["id"].upper() == id_.upper():
                return e
        raise SystemExit("No existe %s. Hay: %s" % (id_, ", ".join(e["id"] for e in self.x[lista]) or "ninguno"))

    def nuevo_id(self, lista, letra):
        return letra + str(1 + max([int(e["id"][1:]) for e in self.x[lista]] or [0]))

    def n_vuelta(self):
        v = self.x["vueltas"]
        return v[-1]["n"] if v else 0


# ---- texto

def tapa(s):
    """Quita claves, tokens y correos antes de guardar nada."""
    s = re.sub(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}", r"\1 ***", s)
    s = re.sub(r"(?i)((?:pass(?:word|wd)?|contrase\w+|token|secret|api[_-]?key|access[_-]?key|authorization|credential)\w*[\"']?\s*[:=]\s*[\"']?)[^\s\"',;]{3,}", r"\1***", s)
    s = re.sub(r"\b(?:gh[pousr]_|github_pat_|sk-|xox[abpr]-|AKIA|AIza)[A-Za-z0-9_-]{10,}", "***", s)
    s = re.sub(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]*", "***", s)
    return re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "***@***", s)


def corta(s, n):
    s = re.sub(r"\s+", " ", s).strip()
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def llano(s):
    s = "".join(c for c in unicodedata.normalize("NFD", s.lower()) if unicodedata.category(c) != "Mn")
    s = re.sub(r"[a-z]:[\\/][^\s\"']+|(?:\.{0,2}/)[^\s\"']+", " ruta ", s)
    return re.sub(r"\s+", " ", re.sub(r"0x[0-9a-f]+|\d+", "#", s)).strip()


def firma(tipo, que):
    return hashlib.sha1((tipo + "|" + llano(que)[:160]).encode("utf-8")).hexdigest()[:12]


GRAVE = re.compile(r"^Traceback \(most recent call last\)|CommandNotFoundException|ParserError:|^fatal: .+|npm ERR!.*|error TS\d+: .+|^FAILED \((?:failures|errors)=.+|^panic: .+|^(?:\w+\.)*\w*(?:Error|Exception): .+", re.M)
AMBIENTE = re.compile(r"(?i)CommandNotFound|not recognized|no se reconoce|command not found|Access is denied|Acceso denegado|PermissionError|EACCES|Application Control|Control de aplicaciones|blocked by|ModuleNotFoundError|No module named")


def que_fallo(txt):
    """De la salida de un comando saca (que, donde), o None si no parece una falla."""
    txt = txt[-20000:].replace("\r", "")
    m = list(GRAVE.finditer(txt))
    if not m:
        return None
    if "Traceback (most recent call last)" in txt:
        cola = txt[txt.rindex("Traceback (most recent call last)"):]
        fin = [x for x in re.findall(r"^(?:\w+\.)*\w*(?:Error|Exception|Interrupt|Exit|Warning)\b.*", cola, re.M)]
        lug = re.findall(r'File "([^"]+)", line \d+, in (\S+)', cola)
        que = fin[0] if fin else cola.strip().splitlines()[-1]
        if que.startswith("KeyboardInterrupt"):
            return None
        return corta(tapa(que), 220), "%s, %s" % (os.path.basename(lug[-1][0]), lug[-1][1]) if lug else ""
    linea = m[-1].group(0)
    if "CommandNotFound" in linea or "ParserError" in linea:
        antes = [x for x in txt[:m[-1].start()].splitlines() if x.strip() and not x.lstrip().startswith("+")]
        linea = next((x for x in antes if re.search(r"no se reconoce|not recognized|:", x)), linea)
    return corta(tapa(linea), 220), ""


# ---- errores

def anota(L, tipo, que, donde="", evidencia="", fuente="claude", costo=0, igual=None, veces=1, revision=""):
    """Agrega un error o suma una repeticion. Si ya estaba resuelto, VOLVIO y su leccion regresa a prueba."""
    que, f = corta(tapa(que), 400), firma(tipo, que)
    e = L.busca("errores", igual) if igual else next((e for e in L.x["errores"] if e["firma"] == f), None)
    if e is None:
        e = {"id": L.nuevo_id("errores", "E"), "tipo": tipo, "que": que, "donde": corta(tapa(donde), 200), "evidencia": corta(tapa(evidencia), 600), "fuente": fuente, "firma": f, "veces": veces,
             "primera": ahora(), "ultima": ahora(), "vuelta": L.n_vuelta(), "costo": costo, "estado": "abierto", "como": "", "prueba": "", "leccion": "", "revision": revision}
        L.x["errores"].append(e)
        return e, "nuevo"
    e["veces"] += veces
    e["ultima"] = ahora()
    e["costo"] = max(e["costo"], costo)
    if evidencia:
        e["evidencia"] = corta(tapa(evidencia), 600)
    if e["estado"] == "ignorado":
        return e, "ignorado"
    if e["estado"] in ("resuelto", "por confirmar"):
        e["estado"], e["vuelta"] = "volvió", L.n_vuelta()
        for l in L.x["lecciones"]:
            if e["id"] in l["de"] and l["estado"] != "retirada":
                l["estado"], l["sin_volver"], l["fallo"] = "en prueba", 0, l.get("fallo", 0) + 1
        return e, "volvió"
    return e, "repetido"


def parecido(L, tipo, que, yo):
    r = [(difflib.SequenceMatcher(None, llano(que), llano(e["que"])).ratio(), e) for e in L.x["errores"] if e["id"] != yo]
    r = [x for x in r if x[0] > .55 and x[0] < 1]
    return max(r, key=lambda x: x[0])[1] if r else None


def junta_auto(L):
    """Pasa a la libreta lo que los ganchos anotaron solos. Devuelve cuantas lineas habia."""
    f, t = L.dir / "auto.jsonl", L.dir / "auto.leyendo"
    try:
        os.replace(f, t)
    except OSError:
        if not t.exists():
            return 0
    n = 0
    for r in t.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            a = json.loads(r)
            anota(L, a["tipo"] if a["tipo"] in TIPOS else "falla", a["que"], a.get("donde", ""), a.get("con", ""), "automático")
            n += 1
        except (ValueError, KeyError):
            continue
    t.unlink()
    return n


vivos = lambda L: [e for e in L.x["errores"] if e["estado"] in ("abierto", "volvió")]
peso = lambda e: (e["estado"] == "volvió", (e["costo"] or 1) * (2 if e["fuente"] == "usuario" else 1) * min(e["veces"], 5), e["ultima"])


def por_tipo(L):
    r = {k: [0, 0] for k in TIPOS}
    for e in L.x["errores"]:
        if e["estado"] != "ignorado":
            r[e["tipo"]][1] += 1
            r[e["tipo"]][0] += e["estado"] != "resuelto"
    return sorted(((k, *v) for k, v in r.items() if v[1]), key=lambda x: (-x[1], -x[2]))


def generales(menos=()):
    """Lecciones que sirven en todos los proyectos, sin repetir las que ya se mostraron."""
    ya = {l["texto"] for l in menos}
    return [g for g in lee(CASA / "generales.json", []) if g["texto"] not in ya]


def importantes(x):
    """Lecciones vigentes: primero las que nacieron de una correccion del usuario, luego las de errores mas caros."""
    E = {e["id"]: e for e in x["errores"]}
    p = lambda l: max((e["fuente"] == "usuario", e["costo"], e["veces"]) for e in (E[i] for i in l["de"]))
    return sorted((l for l in x["lecciones"] if l["estado"] != "retirada"), key=lambda l: (p(l), l["estado"] == "firme"), reverse=True)


# ---- comandos

def ver_inicio(L):
    x, out = L.x, []
    out.append("PROYECTO: %s\nMETA: %s" % (x["nombre"], x["meta"]))
    if x["vueltas"]:
        v = x["vueltas"][-1]
        out.append("ÚLTIMA VUELTA: %d, %s. %s" % (v["n"], "cerrada" if v["cierra"] else "ABIERTA (ciérrala o síguela)", v.get("resumen", "")))
    t = por_tipo(L)
    if t:
        out.append("\nERRORES POR TIPO (abiertos de todos)")
        m = max(a for _, a, _ in t) or 1
        out += ["  %-38s %s %d de %d" % (TIPOS[k], "█" * max(round(12 * a / m), 1 if a else 0), a, b) for k, a, b in t]
    v = sorted(vivos(L), key=peso, reverse=True)
    if v:
        out.append("\nABIERTOS, del más caro al menos (%d)" % len(v))
        out += ["  %s %s%s  [%s%s]" % (e["id"], "VOLVIÓ: " if e["estado"] == "volvió" else "", corta(e["que"], 150), TIPOS[e["tipo"]], ", %d veces" % e["veces"] if e["veces"] > 1 else "") for e in v[:10]]
    for est, tit in (("firme", "LECCIONES FIRMES (ya se comprobaron: síguelas)"), ("en prueba", "LECCIONES EN PRUEBA (síguelas y fíjate si sirven)")):
        l = [l for l in importantes(x) if l["estado"] == est]
        if l:
            out.append("\n" + tit)
            out += ["  %s %s%s" % (i["id"], i["texto"], "  (ya falló %d: reescríbela)" % i["fallo"] if i.get("fallo") else "") for i in l]
    c = [e for e in x["errores"] if e["estado"] == "por confirmar"]
    if c:
        out.append("\nARREGLADOS, FALTA QUE EL USUARIO LO CONFIRME")
        out += ["  %s %s  -> %s" % (e["id"], corta(e["que"], 110), corta(e["como"], 110)) for e in c]
    g = [l for l in generales(x["lecciones"]) if l["estado"] != "retirada"]
    if g:
        out.append("\nLECCIONES DE TODOS LOS PROYECTOS")
        out += ["  %s %s" % (i["id"], i["texto"]) for i in g[-12:]]
    d = [d for d in x["dudas"] if d["estado"] == "abierta"]
    if d:
        out.append("\nHUECOS: lo que todavía no sabemos")
        out += ["  %s %s  (se contesta con: %s)" % (i["id"], i["pregunta"], i["donde"]) for i in d]
    if L.extra["revisiones"] or L.extra["registros"]:
        out.append("\nREVISIONES: %s" % (", ".join(r["nombre"] for r in L.extra["revisiones"]) or "ninguna") + (". Registros: %s" % ", ".join(os.path.basename(r["archivo"]) for r in L.extra["registros"]) if L.extra["registros"] else ""))
    return "\n".join(out)


def revisar(L):
    if not any(v and not v["cierra"] for v in L.x["vueltas"][-1:]):
        abre_vuelta(L)
    for r in L.extra["revisiones"]:
        ini = dt.datetime.now()
        env = {**os.environ, "PYTHONUTF8": "1"}
        try:
            p = subprocess.run(r["comando"], cwd=r.get("carpeta") or L.ruta, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=r.get("segundos", 300))
            txt, ok = (p.stdout or "") + "\n" + (p.stderr or ""), p.returncode == 0
        except subprocess.TimeoutExpired:
            txt, ok = "Tardó más de %d segundos" % r.get("segundos", 300), False
        except OSError as e:
            txt, ok = "No se pudo correr: %s" % e, False
        s = (dt.datetime.now() - ini).total_seconds()
        mios = [e for e in vivos(L) if e.get("revision") == r["nombre"]]
        if ok:
            for e in mios:
                e.update(estado="resuelto", prueba="La revisión «%s» pasó el %s" % (r["nombre"], ahora()), como=e["como"] or "Ver el último cambio")
            print("  BIEN   %s (%.0f s)%s" % (r["nombre"], s, "  resueltos: " + ", ".join(e["id"] for e in mios) if mios else ""))
        else:
            q = que_fallo(txt) or (corta(tapa(next((z for z in reversed(txt.splitlines()) if z.strip()), "salió con error")), 220), "")
            e, est = anota(L, "ambiente" if AMBIENTE.search(q[0]) else "falla", "%s: %s" % (r["nombre"], q[0]), q[1], txt[-600:], "revisión", revision=r["nombre"])
            print("  FALLA  %s (%.0f s)  %s %s: %s" % (r["nombre"], s, e["id"], est, q[0]))
    for r in L.extra["registros"]:
        try:
            tam, ya = os.path.getsize(r["archivo"]), r.get("leido", 0)
            with open(r["archivo"], "rb") as fh:
                fh.seek(ya if ya <= tam else 0)
                txt = fh.read(2_000_000).decode("utf-8", "replace")
                r["leido"] = fh.tell()
        except OSError:
            print("  sin archivo  %s" % r["archivo"])
            continue
        h = [z for z in txt.splitlines() if re.search(r["patron"], z)]
        ids = [anota(L, r.get("tipo", "falla"), re.sub(r"^[\d\-/:. ]+(?:\w{2,3}\s+)?", "", z), os.path.basename(r["archivo"]), z, r.get("fuente", "registro"))[0]["id"] for z in h[-200:]]
        print("  %-6s %s: %d líneas nuevas, %d con problema %s" % ("OJO" if h else "BIEN", os.path.basename(r["archivo"]), len(txt.splitlines()), len(h), ", ".join(sorted(set(ids)))))
    guarda(CASA / "proyectos.json", L.P)


def abre_vuelta(L):
    n = L.n_vuelta() + 1
    L.x["vueltas"].append({"n": n, "abre": ahora(), "cierra": "", "resumen": "", "medida": None, "nuevos": 0, "resueltos": 0, "abiertos": 0})
    return n


def cierra_vuelta(L, resumen, medida):
    v = L.x["vueltas"][-1] if L.x["vueltas"] else None
    if not v or v["cierra"]:
        raise SystemExit("No hay una vuelta abierta. Usa: vuelta abrir")
    v.update(cierra=ahora(), resumen=corta(resumen, 400), medida=medida, nuevos=sum(e["vuelta"] == v["n"] and e["estado"] != "ignorado" for e in L.x["errores"]),
             resueltos=sum(e["estado"] == "resuelto" and e.get("cerrado", v["n"]) == v["n"] for e in L.x["errores"]), abiertos=len(vivos(L)))
    for e in L.x["errores"]:
        if e["estado"] == "resuelto":
            e.setdefault("cerrado", v["n"])
        else:
            e.pop("cerrado", None)
    nuevas = []
    for l in L.x["lecciones"]:
        if l["estado"] == "en prueba" and l["vuelta"] < v["n"] and all(e["estado"] in ("resuelto", "por confirmar", "ignorado") for e in L.x["errores"] if e["id"] in l["de"]):
            l["sin_volver"] += 1
            if l["sin_volver"] >= FIRME:
                l["estado"] = "firme"
                nuevas.append(l["id"])
    return v, nuevas


def tablero(L, abrir):
    x = L.x
    d = {"nombre": x["nombre"], "meta": x["meta"], "cuando": ahora(), "tipos": [[TIPOS[k], a, b] for k, a, b in por_tipo(L)], "vueltas": x["vueltas"], "medida": x.get("medida", ""),
         "errores": [{**{k: e[k] for k in ("id", "que", "donde", "veces", "ultima", "estado", "como", "prueba", "leccion", "fuente")}, "tipo": TIPOS[e["tipo"]]}
                     for e in sorted((e for e in x["errores"] if e["estado"] != "ignorado"), key=lambda e: (e["estado"] != "resuelto", peso(e)), reverse=True)],
         "lecciones": sorted(x["lecciones"], key=lambda l: ("firme", "en prueba", "retirada").index(l["estado"])), "dudas": sorted(x["dudas"], key=lambda d: d["estado"] != "abierta"),
         "generales": [l for l in generales(x["lecciones"]) if l["estado"] != "retirada"]}
    html = (AQUI.parent / "assets" / "tablero.html").read_text(encoding="utf-8").replace("/*DATOS*/{}", json.dumps(d, ensure_ascii=False).replace("</", "<\\/"))
    p = L.dir / "TABLERO.html"
    p.write_text(html, encoding="utf-8")
    if abrir:
        if hasattr(os, "startfile"):
            os.startfile(str(p))
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(p)])
    return p


# ---- ganchos de Claude Code

CORRIGE = re.compile(r"(?i)no me (?:est[aá]s? )?entend|no (?:es|era) (?:eso|as[ií])|est[aá] mal|te equivoc|otra vez (?:lo mismo|fall|sale)|ya te (?:dije|hab[ií]a)|no quiero eso|no funciona|no sirve|sigue (?:fallando|igual|mal)|"
                     r"(?:qu[eé]|donde|d[oó]nde) (?:est[aá] el error|estamos (?:haciendo mal|fallando))|muy complicad|m[aá]s (?:f[aá]cil|simple|sencill)|you(?:'re| are) wrong|that'?s not what|still (?:broken|failing)")


def recuerdo(cwd):
    """Texto corto para el inicio de la sesion. Vacio si no hay proyectos con bucle."""
    P = {r: v for r, v in lista_proyectos().items() if (Path(r) / ".bucle" / "bucle.json").exists()}
    if not P:
        return ""
    r = de_carpeta(cwd, P) or ultimo_usado(P, 14 * 24)
    out = ["BUCLE (libreta de errores y lecciones del usuario). Proyectos: " + "; ".join("%s en %s" % (v["nombre"], k) for k, v in P.items()) + "."]
    if r:
        x = Libreta(r).x
        ab = [e for e in x["errores"] if e["estado"] in ("abierto", "volvió")]
        out.append("Más reciente: %s. Meta: %s" % (x["nombre"], corta(x["meta"], 260)))
        L7 = importantes(x)[:7]
        out += ["- %s (%s) %s" % (l["id"], l["estado"], corta(l["texto"], 230)) for l in L7]
        if ab:
            out.append("Errores abiertos: " + "; ".join("%s %s%s" % (e["id"], "VOLVIÓ " if e["estado"] == "volvió" else "", corta(e["que"], 90)) for e in sorted(ab, key=peso, reverse=True)[:4]))
        d = [i for i in x["dudas"] if i["estado"] == "abierta"]
        if d:
            out.append("Huecos: " + "; ".join("%s %s" % (i["id"], corta(i["pregunta"], 110)) for i in d[:3]))
    out += ["- %s (general) %s" % (l["id"], corta(l["texto"], 200)) for l in generales(L7 if r else ()) if l["estado"] != "retirada"][-4:]
    out.append("Al trabajar en uno de estos proyectos, usa la skill bucle: primero recordar, al final guardar lo aprendido.")
    return "\n".join(out)[:3800]


def gancho(e):
    """Un evento de Claude Code. Devuelve el texto para el modelo, o None."""
    ev, cwd = e.get("hook_event_name", ""), e.get("cwd") or os.getcwd()
    if ev == "SessionStart":
        return recuerdo(cwd) or None
    P = lista_proyectos()
    if not P:
        return None
    if ev == "UserPromptSubmit":
        r = de_carpeta(cwd, P) or ultimo_usado(P, 12)
        if r and CORRIGE.search(e.get("prompt", "")[:4000]):
            return ("BUCLE: este mensaje parece una corrección del usuario en «%s». Si lo es: anótala como error (tipo entendimiento, complicado o resultado, --fuente usuario), revisa si una lección ya lo decía "
                    "y no bastó, y cambia lo que haces, no solo lo que dices." % P[r]["nombre"])
        return None
    if ev not in ("PostToolUse", "PostToolUseFailure") or e.get("is_interrupt"):
        return None
    ti = json.dumps(e.get("tool_input", {}), ensure_ascii=False).replace("\\\\", "\\")
    r = del_texto(ti, P) or de_carpeta(cwd, P)
    if not r:
        return None
    if ev == "PostToolUseFailure":
        txt = str(e.get("error", ""))
        q = que_fallo(txt)
        if not q:
            lin = [z for z in txt.splitlines() if z.strip() and not re.match(r"Exit code \d+$", z.strip())]
            if not lin:
                return None
            q = corta(tapa(lin[0]), 220), ""
    else:
        o = e.get("tool_response")
        q = que_fallo("%s\n%s" % (o.get("stdout", ""), o.get("stderr", "")) if isinstance(o, dict) else str(o or ""))
    if not q:
        return None
    f = Path(r) / ".bucle" / "auto.jsonl"
    if f.parent.exists() and not (f.exists() and f.stat().st_size > 400_000):
        con = e.get("tool_input", {})
        con = con.get("command") or con.get("file_path") or "" if isinstance(con, dict) else ""
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"t": ahora(), "tipo": "ambiente" if AMBIENTE.search(q[0]) else "falla", "que": q[0], "donde": q[1], "con": "%s: %s" % (e.get("tool_name", ""), corta(tapa(str(con)), 240))}, ensure_ascii=False) + "\n")
    return None


def entrada_gancho(asinc):
    h = {"type": "command", "command": sys.executable, "args": ["-X", "utf8", str(Path(__file__).resolve()), "gancho"], "timeout": 15}
    return {**h, "async": True} if asinc else h


GANCHOS = (("SessionStart", "", False), ("UserPromptSubmit", "", False), ("PostToolUse", "Bash|PowerShell", True), ("PostToolUseFailure", "", True))
mio = lambda h: "bucle.py" in json.dumps(h)


def ganchos(accion):
    s = lee(AJUSTES, {})
    h = s.get("hooks", {})
    if accion == "ver":
        return "\n".join("%-20s %s" % (ev, "puesto" if any(mio(g) for g in h.get(ev, [])) else "NO puesto") for ev, _, _ in GANCHOS)
    if AJUSTES.exists():
        (AJUSTES.parent / "settings.json.antes-de-bucle").write_bytes(AJUSTES.read_bytes())
    for ev in list(h):
        h[ev] = [g for g in h[ev] if not mio(g)]
        if not h[ev]:
            del h[ev]
    if accion == "poner":
        for ev, m, a in GANCHOS:
            h.setdefault(ev, []).append({**({"matcher": m} if m else {}), "hooks": [entrada_gancho(a)]})
    if h:
        s["hooks"] = h
    else:
        s.pop("hooks", None)
    guarda(AJUSTES, s)
    return ganchos("ver")


# ---- entrada

def main(argv=None):
    for f in (sys.stdout, sys.stderr):
        try:
            f.reconfigure(encoding="utf-8", errors="replace")
        except AttributeError:
            pass
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["gancho"]:                                   # nunca debe estorbarle a Claude Code
        try:
            t = gancho(json.loads(sys.stdin.buffer.read().decode("utf-8-sig", "replace") or "{}"))
            if t:
                print(t)
        except (Exception, SystemExit):
            pass
        return 0
    a = argparse.ArgumentParser(prog="bucle", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    c = a.add_subparsers(dest="cmd", required=True)

    def sub(n, *pos, **op):
        p = c.add_parser(n)
        p.add_argument("--proyecto")
        for z in pos:
            p.add_argument(z)
        for k, v in op.items():
            p.add_argument("--" + k.replace("_", "-"), **v)
        return p
    ob = {"required": True}
    sub("crear", nombre={}, meta={}, medida={}, carpeta={"action": "append", "default": []})
    sub("inicio"), sub("revisar"), sub("proyectos")
    sub("revision", nombre=ob, comando=ob, carpeta={}, segundos={"type": int, "default": 300})
    sub("registro", archivo=ob, patron=ob, tipo={"choices": list(TIPOS), "default": "falla"}, fuente={"default": "registro"}, desde_ya={"action": "store_true"})
    sub("error", tipo={"required": True, "choices": list(TIPOS)}, que=ob, donde={"default": ""}, evidencia={"default": ""}, costo={"type": int, "default": 0, "choices": range(6)}, igual_a={}, fuente={"default": "claude"})
    sub("resuelto", "id", como=ob, prueba=ob)
    sub("confirmar", "id")
    sub("ignorar", "id", por=ob)
    sub("leccion", texto=ob, de=ob, general={"action": "store_true"})
    sub("retirar", "id", por=ob)
    sub("duda", pregunta=ob, donde={"default": "proyecto", "choices": ("proyecto", "fuentes", "web", "usuario")})
    sub("respuesta", "id", texto=ob, fuente={"default": ""})
    sub("vuelta", "accion", resumen={"default": ""}, medida={"type": float})
    sub("tablero", abrir={"action": "store_true"})
    sub("ganchos", "accion")
    o = a.parse_args(argv)
    if o.cmd == "ganchos":
        if o.accion not in ("poner", "quitar", "ver"):
            a.error("ganchos poner | quitar | ver")
        print(ganchos(o.accion))
        return 0
    P = lista_proyectos()
    if o.cmd == "proyectos":
        print("\n".join("%s: %s (usado %s)" % (v["nombre"], r, v.get("ultimo", "?")) for r, v in P.items()) or "Ningún proyecto usa bucle todavía.")
        return 0
    ruta = o.proyecto or (os.getcwd() if o.cmd == "crear" else de_carpeta(os.getcwd(), P) or ultimo_usado(P, 12) or os.getcwd())
    L = Libreta(ruta)
    if o.cmd == "crear":
        if not L.existe():
            if not (o.nombre and o.meta):
                a.error("para empezar hacen falta --nombre y --meta")
            L.x = {"version": 1, "nombre": o.nombre, "meta": o.meta, "medida": o.medida or "", "errores": [], "lecciones": [], "dudas": [], "vueltas": []}
        else:
            L.x.update({k: v for k, v in (("nombre", o.nombre), ("meta", o.meta), ("medida", o.medida)) if v})
        L.guarda()
        L.extra["carpetas"] = sorted(set(L.extra["carpetas"]) | {str(Path(z).resolve()) for z in o.carpeta})
        guarda(CASA / "proyectos.json", L.P)
        print("Libreta lista en %s" % L.dir)
        return 0
    if not L.existe():
        raise SystemExit("«%s» todavía no usa bucle. Empieza con: crear --proyecto RUTA --nombre N --meta \"...\"" % ruta)
    if L.ruta not in P:
        raise SystemExit("Esta carpeta trae una libreta que no se creó en esta computadora (%s). Revísala y, si confías en ella, regístrala con: crear --proyecto \"%s\"" % (L.f, L.ruta))
    x = L.x
    if not o.proyecto and o.cmd != "inicio":
        print("[%s]" % x["nombre"], end=" ")                     # para notar a tiempo si no era este proyecto
    if o.cmd == "inicio":
        n = junta_auto(L)
        L.guarda()
        print(ver_inicio(L) + ("\n\n(%d fallas anotadas solas desde la última vez; ya están arriba)" % n if n else ""))
    elif o.cmd == "revision":
        com = [z.strip('"') for z in shlex.split(o.comando, posix=False)] if os.name == "nt" else shlex.split(o.comando)
        L.extra["revisiones"] = [r for r in L.extra["revisiones"] if r["nombre"] != o.nombre] + [{"nombre": o.nombre, "comando": com, "carpeta": str(Path(o.carpeta).resolve()) if o.carpeta else "", "segundos": o.segundos}]
        guarda(CASA / "proyectos.json", L.P)
        print("Revisión «%s»: %s" % (o.nombre, com))
    elif o.cmd == "registro":
        re.compile(o.patron)
        f = str((Path(L.ruta) / o.archivo).resolve())
        L.extra["registros"] = [r for r in L.extra["registros"] if r["archivo"] != f] + [{"archivo": f, "patron": o.patron, "tipo": o.tipo, "fuente": o.fuente, "leido": os.path.getsize(f) if o.desde_ya and os.path.exists(f) else 0}]
        guarda(CASA / "proyectos.json", L.P)
        print("Registro vigilado: %s" % f)
    elif o.cmd == "revisar":
        junta_auto(L)
        revisar(L)
        L.guarda()
    elif o.cmd == "error":
        e, est = anota(L, o.tipo, o.que, o.donde, o.evidencia, o.fuente, o.costo, o.igual_a)
        L.guarda()
        print("%s %s%s" % (e["id"], est, " (van %d)" % e["veces"] if e["veces"] > 1 else ""))
        if est == "volvió":
            print("Ya estaba resuelto así: %s\nLa lección %s no bastó. Busca la causa de fondo y reescríbela." % (e["como"], e["leccion"] or "(no había)"))
        elif est == "nuevo":
            z = parecido(L, o.tipo, o.que, e["id"])
            if z:
                print("Se parece a %s (%s): %s\nSi es el mismo, bórralo con «ignorar %s --por repetido» y usa --igual-a %s." % (z["id"], z["estado"], corta(z["que"], 120), e["id"], z["id"]))
    elif o.cmd == "resuelto":
        e = L.busca("errores", o.id)
        if len(o.prueba.split()) < 4:
            raise SystemExit("Falta la prueba: qué corriste o miraste para saber que ya quedó, y qué salió.")
        e.update(estado="por confirmar" if e["fuente"] == "usuario" else "resuelto", como=corta(tapa(o.como), 400), prueba=corta(tapa(o.prueba), 400))
        L.guarda()
        print("%s %s. %s" % (e["id"], "resuelto" if e["estado"] == "resuelto" else "arreglado, por confirmar: lo marcó el usuario, así que enséñaselo y ciérralo con «confirmar» cuando diga que sí", "" if e["leccion"] else "Falta su lección: leccion --texto \"Cuando.., haz.., porque..\" --de %s" % e["id"]))
    elif o.cmd == "confirmar":
        e = L.busca("errores", o.id)
        if not e["prueba"]:
            raise SystemExit("%s todavía no tiene arreglo. Primero: resuelto %s --como --prueba" % (e["id"], e["id"]))
        e["estado"] = "resuelto"
        L.guarda()
        print("%s resuelto y confirmado por el usuario" % e["id"])
    elif o.cmd == "ignorar":
        e = L.busca("errores", o.id)
        e.update(estado="ignorado", como="Ignorado: " + corta(o.por, 200))
        L.guarda()
        print("%s ignorado" % e["id"])
    elif o.cmd == "leccion":
        de = [L.busca("errores", z.strip())["id"] for z in o.de.split(",")]
        if len(o.texto.split()) > 60:
            raise SystemExit("Muy larga (%d palabras). Déjala en una regla de 60 palabras o menos que se pueda seguir." % len(o.texto.split()))
        l = {"id": L.nuevo_id("lecciones", "L"), "texto": tapa(o.texto.strip()), "de": de, "estado": "en prueba", "creada": ahora(), "vuelta": L.n_vuelta(), "sin_volver": 0, "fallo": 0}
        for z in x["lecciones"]:
            if z["estado"] != "retirada" and set(z["de"]) & set(de) and z.get("fallo"):
                z.update(estado="retirada", por="La reemplaza %s" % l["id"])
        x["lecciones"].append(l)
        for z in de:
            L.busca("errores", z)["leccion"] = l["id"]
        if o.general:
            G = generales()
            G.append({"id": "G%d" % (1 + max([int(g["id"][1:]) for g in G] or [0])), "texto": l["texto"], "de": "%s %s" % (x["nombre"], l["id"]), "estado": "en uso", "creada": ahora()})
            guarda(CASA / "generales.json", G)
        L.guarda()
        print("%s en prueba%s" % (l["id"], ", y también como lección general" if o.general else ""))
    elif o.cmd == "retirar":
        if o.id.upper().startswith("G"):
            G = generales()
            g = next((g for g in G if g["id"] == o.id.upper()), None) or sys.exit("No existe %s" % o.id)
            g.update(estado="retirada", por=corta(o.por, 200))
            guarda(CASA / "generales.json", G)
        else:
            L.busca("lecciones", o.id).update(estado="retirada", por=corta(o.por, 200))
            L.guarda()
        print("%s retirada" % o.id.upper())
    elif o.cmd == "duda":
        d = {"id": L.nuevo_id("dudas", "D"), "pregunta": corta(o.pregunta, 300), "donde": o.donde, "estado": "abierta", "respuesta": "", "fuente": "", "creada": ahora()}
        x["dudas"].append(d)
        L.guarda()
        print("%s abierta" % d["id"])
    elif o.cmd == "respuesta":
        L.busca("dudas", o.id).update(estado="contestada", respuesta=corta(tapa(o.texto), 600), fuente=corta(o.fuente, 300))
        L.guarda()
        print("%s contestada" % o.id.upper())
    elif o.cmd == "vuelta":
        if o.accion == "abrir":
            if x["vueltas"] and not x["vueltas"][-1]["cierra"]:
                print("La vuelta %d sigue abierta" % x["vueltas"][-1]["n"])
            else:
                print("Vuelta %d" % abre_vuelta(L))
        elif o.accion == "cerrar":
            if not o.resumen:
                a.error("vuelta cerrar --resumen \"qué cambió y cómo se comprobó\"")
            junta_auto(L)
            v, f = cierra_vuelta(L, o.resumen, o.medida)
            print("Vuelta %d cerrada: %d errores nuevos, %d resueltos, %d abiertos.%s" % (v["n"], v["nuevos"], v["resueltos"], v["abiertos"], " Lecciones que ya son firmes: %s." % ", ".join(f) if f else ""))
        else:
            a.error("vuelta abrir | cerrar")
        L.guarda()
    elif o.cmd == "tablero":
        junta_auto(L)
        L.guarda()
        print(tablero(L, o.abrir))
    return 0


if __name__ == "__main__":
    sys.exit(main())
