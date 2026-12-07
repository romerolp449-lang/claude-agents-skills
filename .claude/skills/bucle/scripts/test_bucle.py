"""Pruebas de bucle.py. Corre en carpetas temporales: no toca la libreta ni los ajustes reales.  python test_bucle.py"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

T = Path(tempfile.mkdtemp(prefix="bucle_"))
os.environ["BUCLE_HOME"], os.environ["BUCLE_SETTINGS"] = str(T / "casa"), str(T / "settings.json")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import bucle as b  # noqa: E402

N = [0]


def corre(*a):
    s = io.StringIO()
    with contextlib.redirect_stdout(s):
        b.main(list(a))
    return s.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        N[0] += 1
        self.p = T / ("proy %d" % N[0])                          # con espacio, como muchas carpetas de Windows
        self.p.mkdir()
        corre("crear", "--proyecto", str(self.p), "--nombre", "Prueba", "--meta", "Que funcione")

    def c(self, *a):
        return corre(a[0], "--proyecto", str(self.p), *a[1:])

    def x(self):
        return json.loads((self.p / ".bucle" / "bucle.json").read_text(encoding="utf-8"))

    def gancho(self, **e):
        return b.gancho({"cwd": str(self.p), **e})


class Libreta(Base):
    def test_crear_no_borra_y_no_se_sube_a_git(self):
        self.c("error", "--tipo", "falla", "--que", "se cae")
        self.c("crear", "--meta", "Otra meta")
        self.assertEqual((self.x()["meta"], len(self.x()["errores"])), ("Otra meta", 1))
        self.assertEqual((self.p / ".bucle" / ".gitignore").read_text().strip(), "*")

    def test_repetido_aunque_cambien_numeros_y_rutas(self):
        self.c("error", "--tipo", "falla", "--que", "No abre C:\\a\\b.txt en la línea 12")
        self.assertIn("repetido (van 2)", self.c("error", "--tipo", "falla", "--que", "No abre C:\\otra\\z.txt en la línea 99"))

    def test_avisa_si_se_parece(self):
        self.c("error", "--tipo", "entendimiento", "--que", "Contesté si la regla gana y pedía dónde rebota el precio")
        self.assertIn("Se parece a E1", self.c("error", "--tipo", "entendimiento", "--que", "Contesté si la regla gana dinero y pedía dónde rebota"))

    def test_no_acepta_arreglo_sin_prueba(self):
        self.c("error", "--tipo", "falla", "--que", "se cae")
        with self.assertRaises(SystemExit):
            self.c("resuelto", "E1", "--como", "lo cambié", "--prueba", "ya quedó")
        self.assertEqual(self.x()["errores"][0]["estado"], "abierto")

    def test_si_vuelve_la_leccion_regresa_a_prueba_y_se_reemplaza(self):
        self.c("vuelta", "abrir")
        self.c("error", "--tipo", "falla", "--que", "se cae al abrir")
        self.c("resuelto", "E1", "--como", "revisé el archivo", "--prueba", "corrí las pruebas y pasaron las 3")
        self.c("leccion", "--texto", "Cuando abras, revisa que exista, porque si no se cae", "--de", "E1")
        self.c("vuelta", "cerrar", "--resumen", "uno")
        for k in (2, 3):
            self.c("vuelta", "abrir")
            s = self.c("vuelta", "cerrar", "--resumen", "vuelta %d" % k)
        self.assertIn("firmes: L1", s)
        self.assertEqual(self.x()["lecciones"][0]["estado"], "firme")
        s = self.c("error", "--tipo", "falla", "--que", "se cae al abrir")
        self.assertIn("volvió", s)
        self.assertIn("L1 no bastó", s)
        self.assertEqual((self.x()["errores"][0]["estado"], self.x()["lecciones"][0]["estado"]), ("volvió", "en prueba"))
        self.c("leccion", "--texto", "Cuando abras, usa la función segura, porque revisar a mano se olvida", "--de", "E1")
        self.assertEqual([l["estado"] for l in self.x()["lecciones"]], ["retirada", "en prueba"])

    def test_lo_que_marca_el_usuario_lo_confirma_el_usuario(self):
        self.c("error", "--tipo", "complicado", "--que", "son muchas pantallas", "--fuente", "usuario")
        with self.assertRaises(SystemExit):
            self.c("confirmar", "E1")
        self.assertIn("por confirmar", self.c("resuelto", "E1", "--como", "una sola", "--prueba", "conté las líneas y son 14"))
        self.assertIn("FALTA QUE EL USUARIO", self.c("inicio"))
        self.c("confirmar", "E1")
        self.assertEqual(self.x()["errores"][0]["estado"], "resuelto")
        self.assertIn("volvió", self.c("error", "--tipo", "complicado", "--que", "son muchas pantallas", "--fuente", "usuario"))

    def test_al_abrir_sesion_van_primero_las_lecciones_del_usuario(self):
        self.c("error", "--tipo", "entendimiento", "--que", "contesté otra cosa", "--fuente", "usuario")
        self.c("leccion", "--texto", "Contesta primero lo que preguntó", "--de", "E1")
        for k, s in enumerate("uno dos tres cuatro cinco seis siete ocho nueve".split(), 2):
            self.c("error", "--tipo", "falla", "--que", "falla " + s * 5)
            self.c("leccion", "--texto", "Lección técnica " + s, "--de", "E%d" % k)
        s = self.gancho(hook_event_name="SessionStart")
        self.assertLess(s.index("Contesta primero"), s.index("Lección técnica"))

    def test_leccion_larga_o_sin_error_no_pasa(self):
        self.c("error", "--tipo", "falla", "--que", "se cae")
        for a in (("--texto", "palabra " * 61, "--de", "E1"), ("--texto", "Cuando x, haz y", "--de", "E9")):
            with self.assertRaises(SystemExit):
                self.c("leccion", *a)

    def test_general_llega_a_otro_proyecto(self):
        self.c("error", "--tipo", "sin-comprobar", "--que", "dije que servía sin probar")
        self.c("leccion", "--texto", "Antes de decir que sirve, pruébalo", "--de", "E1", "--general")
        otro = T / "otro"
        otro.mkdir(exist_ok=True)
        corre("crear", "--proyecto", str(otro), "--nombre", "Otro", "--meta", "x")
        self.assertIn("Antes de decir que sirve, pruébalo", corre("inicio", "--proyecto", str(otro)))

    def test_sin_proyecto_dice_en_cual_anoto(self):
        a = os.getcwd()
        try:
            os.chdir(tempfile.gettempdir())
            self.assertTrue(corre("error", "--tipo", "falla", "--que", "algo raro").startswith("[Prueba]"))
        finally:
            os.chdir(a)

    def test_dudas_y_tablero(self):
        self.c("duda", "--pregunta", "¿Con </script> se rompe?", "--donde", "usuario")
        self.c("respuesta", "D1", "--texto", "No", "--fuente", "prueba")
        self.c("error", "--tipo", "logica", "--que", "suma mal <b>")
        h = Path(self.c("tablero").strip()).read_text(encoding="utf-8")
        self.assertEqual(h.count("</script>"), 1)
        self.assertNotIn("/*DATOS*/", h)

    def test_tapa_secretos(self):
        s = b.tapa('password=hola123 token: "abcDEF12345" Authorization: Bearer abcdefghijk yo@correo.com ghp_' + "a" * 30)
        for malo in ("hola123", "abcDEF12345", "abcdefghijk", "yo@correo", "ghp_a"):
            self.assertNotIn(malo, s)


class Revisar(Base):
    def test_revision_falla_se_arregla_y_vuelve(self):
        f = self.p / "cosa.py"
        f.write_text("raise ValueError('dato 5 malo')", encoding="utf-8")
        self.c("revision", "--nombre", "cosa", "--comando", '"%s" cosa.py' % sys.executable)
        self.assertIn("FALLA", self.c("revisar"))
        e = self.x()["errores"][0]
        self.assertEqual((e["que"], e["estado"], e["fuente"]), ("cosa: ValueError: dato 5 malo", "abierto", "revisión"))
        f.write_text("print('bien')", encoding="utf-8")
        self.assertIn("resueltos: E1", self.c("revisar"))
        self.assertIn("pasó", self.x()["errores"][0]["prueba"])
        f.write_text("raise ValueError('dato 7 malo')", encoding="utf-8")
        self.assertIn("volvió", self.c("revisar"))

    def test_registro_lee_solo_lo_nuevo(self):
        f = self.p / "bot.log"
        f.write_text("2026-12-07 09:00 NY  todo bien\n2026-12-07 09:01 NY  ERROR orden rechazada 10016\n", encoding="utf-8")
        self.c("registro", "--archivo", "bot.log", "--patron", "ERROR|rechazada")
        self.assertIn("1 con problema E1", self.c("revisar"))
        self.assertIn("0 líneas nuevas", self.c("revisar"))
        with open(f, "a", encoding="utf-8") as fh:
            fh.write("2026-12-08 10:15 NY  ERROR orden rechazada 10019\n")
        self.c("revisar")
        self.assertEqual([(e["id"], e["veces"]) for e in self.x()["errores"]], [("E1", 2)])

    def test_las_notas_del_usuario_entran_como_correcciones(self):
        (self.p / "notas.txt").write_text("\ufeffMIS CORRECCIONES. Aquí anotas.\n\n[2026-12-07 08:00]  GOLD en 3763\nla 14 está mal, ahí es compra\n", encoding="utf-8")
        self.c("registro", "--archivo", "notas.txt", "--patron", r"^(?!\ufeff|\[|MIS CORRECCIONES)\s*\S", "--tipo", "entendimiento", "--fuente", "usuario")
        self.c("revisar")
        self.assertEqual([(e["que"], e["tipo"], e["fuente"]) for e in self.x()["errores"]], [("la 14 está mal, ahí es compra", "entendimiento", "usuario")])

    def test_carpeta_ajena_no_corre_comandos_ni_se_lee(self):
        otra = T / "descargada"
        (otra / ".bucle").mkdir(parents=True)
        (otra / ".bucle" / "bucle.json").write_text((self.p / ".bucle" / "bucle.json").read_text(encoding="utf-8"), encoding="utf-8")
        with self.assertRaises(SystemExit):
            corre("revisar", "--proyecto", str(otra))
        self.assertNotIn("descargada", b.recuerdo(str(otra)))


TB = 'Traceback (most recent call last):\n  File "C:\\x\\mapa.py", line 60, in zonas\n    f()\nTypeError: no se puede sumar 3\n'


class Ganchos(Base):
    def test_anota_solo_la_falla_aunque_el_comando_termine_bien(self):
        self.gancho(hook_event_name="PostToolUse", tool_name="PowerShell", tool_input={"command": "python mapa.py"}, tool_response={"stdout": TB, "stderr": ""})
        self.gancho(hook_event_name="PostToolUseFailure", tool_name="Bash", tool_input={"command": "python mapa.py"}, error="Exit code 1\n" + TB)
        self.assertIn("2 fallas anotadas solas", self.c("inicio"))
        e = self.x()["errores"]
        self.assertEqual([(e[0]["que"], e[0]["donde"], e[0]["veces"])], [("TypeError: no se puede sumar 3", "mapa.py, zonas", 2)])
        self.assertFalse((self.p / ".bucle" / "auto.leyendo").exists())

    def test_no_anota_lo_que_salio_bien_ni_interrupciones(self):
        for e in ({"hook_event_name": "PostToolUse", "tool_response": {"stdout": "0 errores, todo bien", "stderr": ""}}, {"hook_event_name": "PostToolUseFailure", "error": "Exit code 1"},
                  {"hook_event_name": "PostToolUseFailure", "error": TB, "is_interrupt": True}):
            self.gancho(tool_name="Bash", tool_input={"command": "x"}, **e)
        self.assertFalse((self.p / ".bucle" / "auto.jsonl").exists())

    def test_reconoce_el_proyecto_por_la_ruta_del_comando(self):
        b.gancho({"cwd": str(T), "hook_event_name": "PostToolUse", "tool_name": "PowerShell", "tool_input": {"command": 'python "%s"' % (self.p / "a.py")}, "tool_response": {"stdout": TB, "stderr": ""}})
        self.assertTrue((self.p / ".bucle" / "auto.jsonl").exists())

    def test_fuera_de_los_proyectos_no_guarda_nada(self):
        antes = sorted(str(f) for f in T.rglob("auto.jsonl"))
        b.gancho({"cwd": tempfile.gettempdir(), "hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": "ls"}, "tool_response": {"stdout": TB, "stderr": ""}})
        self.assertEqual(antes, sorted(str(f) for f in T.rglob("auto.jsonl")))

    def test_powershell_comando_que_no_existe(self):
        s = "claude : El término 'claude' no se reconoce como nombre de un cmdlet\nEn línea: 1\n+ claude\n    + CategoryInfo : ObjectNotFound\n    + FullyQualifiedErrorId : CommandNotFoundException"
        self.assertIn("no se reconoce", b.que_fallo(s)[0])

    def test_detecta_correcciones(self):
        for s in ("no me estás entendiendo", "eso está mal", "quiero que sea más fácil", "sigue fallando"):
            self.assertIn("corrección", self.gancho(hook_event_name="UserPromptSubmit", prompt=s) or "", s)
        for s in ("agrega el oro", "gracias, quedó muy bien", "adelante"):
            self.assertIsNone(self.gancho(hook_event_name="UserPromptSubmit", prompt=s), s)

    def test_inicio_de_sesion_trae_las_lecciones(self):
        self.c("error", "--tipo", "complicado", "--que", "muchas pantallas")
        self.c("leccion", "--texto", "Cuando muestres algo, una sola pantalla", "--de", "E1")
        s = self.gancho(hook_event_name="SessionStart", source="startup")
        self.assertIn("una sola pantalla", s)
        self.assertLess(len(s), 4000)

    def test_como_lo_llama_claude_code(self):
        h = b.entrada_gancho(False)
        for entra in (json.dumps({"hook_event_name": "SessionStart", "cwd": str(self.p)}), "esto no es json", ""):
            r = subprocess.run([h["command"], *h["args"]], input=entra.encode(), capture_output=True, timeout=30)
            self.assertEqual((r.returncode, r.stderr), (0, b""))
        self.c("error", "--tipo", "falla", "--que", "algo")
        self.c("leccion", "--texto", "Lección con eñe y acentos", "--de", "E1")
        for marca in (b"", b"\xef\xbb\xbf"):                     # con y sin la marca que agrega PowerShell
            r = subprocess.run([h["command"], *h["args"]], input=marca + json.dumps({"hook_event_name": "SessionStart", "cwd": str(self.p)}).encode(), capture_output=True, timeout=30)
            self.assertIn("Lección con eñe y acentos", r.stdout.decode("utf-8"))

    def test_poner_y_quitar_respeta_lo_que_ya_habia(self):
        antes = {"model": "x", "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "otro"}]}], "PostToolUse": [{"matcher": "Edit", "hooks": [{"type": "command", "command": "formato"}]}]}}
        b.AJUSTES.write_text(json.dumps(antes), encoding="utf-8")
        for _ in range(2):                                       # dos veces no lo duplica
            b.ganchos("poner")
        s = json.loads(b.AJUSTES.read_text(encoding="utf-8"))
        self.assertEqual([len(s["hooks"][e]) for e in ("Stop", "PostToolUse", "SessionStart", "UserPromptSubmit", "PostToolUseFailure")], [1, 2, 1, 1, 1])
        b.ganchos("quitar")
        self.assertEqual(json.loads(b.AJUSTES.read_text(encoding="utf-8")), antes)

    def test_ajustes_rotos_no_se_tocan(self):
        b.AJUSTES.write_text("{roto", encoding="utf-8")
        with self.assertRaises(SystemExit):
            b.ganchos("poner")
        self.assertEqual(b.AJUSTES.read_text(encoding="utf-8"), "{roto")
        b.AJUSTES.unlink()


if __name__ == "__main__":
    unittest.main(verbosity=1)
