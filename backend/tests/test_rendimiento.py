"""Pruebas de rendimiento: mediciones, enrutamiento por complejidad, historial compacto y
failover rápido (sin llamar a ninguna API real).
Ejecutar:  cd backend && python -m unittest discover tests -v

La primera parte no necesita dependencias. La segunda (clases con 'Nucleo') usa app.py y
necesita lo mismo que las demás pruebas: pip install -r requirements.txt httpx"""
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

_tmp = tempfile.mkdtemp()
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_tmp}/test_rendimiento.db")
os.environ.setdefault("CODIA_RUTA_RAPIDA", "0")  # igual que las demás pruebas; aquí se activa a mano
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import rendimiento  # noqa: E402
from claves import PoolClaves, es_error_de_servicio  # noqa: E402
from rendimiento import (  # noqa: E402
    Medidor, clasificar_consulta, compactar_historial, medir_stream, orden_proveedores,
)

try:
    import app as codia  # noqa: E402
    HAY_DEPS = True
except ImportError:
    HAY_DEPS = False

TODOS = {"gemini": True, "groq": True, "compatibles": True}


class TestClasificar(unittest.TestCase):
    def test_saludos_y_preguntas_cortas_son_simples(self):
        for q in ["hola", "¿Cuál es la capital de Ecuador?", "Gracias!", "¿Qué es la fotosíntesis?",
                  "¿quién te creó?", "dime un chiste corto"]:
            self.assertEqual(clasificar_consulta(q), "simple", q)

    def test_codigo_y_formatos_especiales_son_complejos(self):
        for q in ["escribe un programa en python que sume", "tengo un error en mi código", "hazme una página web",
                  "mapa mental del sistema solar", "diagrama de flujo de un if", "resuelve este ejercicio de física",
                  "explícame paso a paso", "dibuja el cuerpo libre de un bloque", "qué es C++", "```print(1)```",
                  "hazme un organigrama de la empresa", "causa-efecto del calentamiento global"]:
            self.assertEqual(clasificar_consulta(q), "compleja", q)

    def test_largo_o_muchas_lineas_es_complejo(self):
        self.assertEqual(clasificar_consulta("a" * 400), "compleja")
        self.assertEqual(clasificar_consulta("\n".join(["linea"] * 8)), "compleja")

    def test_imagen_o_documento_son_multimodal(self):
        self.assertEqual(clasificar_consulta("hola", hay_imagen=True), "multimodal")
        self.assertEqual(clasificar_consulta("hola", hay_documento=True), "multimodal")

    def test_seguimiento_de_codigo_o_documento_es_complejo(self):
        self.assertEqual(clasificar_consulta("¿y si uso un for?", contexto_codigo=True), "compleja")
        self.assertEqual(clasificar_consulta("¿y la conclusión?", contexto_documento=True), "compleja")


class TestOrden(unittest.TestCase):
    def setUp(self):
        self.m = Medidor()

    def test_simple_con_ruta_rapida_va_primero_a_groq(self):
        self.assertEqual(orden_proveedores("simple", TODOS, self.m, ruta_rapida=True), ["groq", "gemini", "compatibles"])

    def test_simple_sin_ruta_rapida_conserva_el_orden_de_siempre(self):
        self.assertEqual(orden_proveedores("simple", TODOS, self.m, ruta_rapida=False), ["gemini", "groq", "compatibles"])

    def test_compleja_y_multimodal_empiezan_por_gemini(self):
        for ruta in ("compleja", "multimodal"):
            self.assertEqual(orden_proveedores(ruta, TODOS, self.m, ruta_rapida=True)[0], "gemini")

    def test_solo_incluye_proveedores_disponibles(self):
        self.assertEqual(orden_proveedores("simple", {"gemini": True}, self.m, ruta_rapida=True), ["gemini"])
        self.assertEqual(orden_proveedores("simple", {}, self.m, ruta_rapida=True), [])

    def test_si_gemini_es_claramente_mas_rapido_se_invierte(self):
        for _ in range(3):
            self.m.registrar("gemini", "m", "simple", True, 0.5, 1.0)
            self.m.registrar("groq", "m", "simple", True, 2.0, 3.0)
        self.assertEqual(orden_proveedores("simple", TODOS, self.m, ruta_rapida=True)[:2], ["gemini", "groq"])

    def test_proveedor_pausado_pasa_al_final_pero_no_se_descarta(self):
        for _ in range(2):
            self.m.registrar("groq", "m", "simple", False, None, 20.0, Exception("Request timed out"))
        self.assertTrue(self.m.en_pausa("groq"))
        self.assertEqual(orden_proveedores("simple", TODOS, self.m, ruta_rapida=True), ["gemini", "compatibles", "groq"])
        self.assertEqual(orden_proveedores("simple", {"groq": True}, self.m, ruta_rapida=True), ["groq"])


class TestMedidor(unittest.TestCase):
    def setUp(self):
        self.m = Medidor()
        self._p = mock.patch.object(rendimiento, "MEDIR_TIEMPOS", False)
        self._p.start()

    def tearDown(self):
        self._p.stop()

    def test_resumen_con_ttfb_y_fallos(self):
        self.m.registrar("groq", "x", "simple", True, 0.4, 1.0, chars=10)
        self.m.registrar("groq", "x", "simple", True, 0.6, 1.2, chars=10)
        self.m.registrar("groq", "x", "simple", False, None, 2.0, Exception("400 bad"))
        r = self.m.resumen()["proveedores"]["groq"]
        self.assertEqual((r["llamadas"], r["ok"], r["fallos"]), (3, 2, 1))
        self.assertAlmostEqual(r["ttfb_p50_s"], 0.6, places=2)
        self.assertFalse(r["en_pausa"])

    def test_solo_los_fallos_de_servicio_pausan(self):
        for _ in range(5):
            self.m.registrar("gemini", "x", "s", False, None, 1.0, Exception("429 RESOURCE_EXHAUSTED"))
            self.m.registrar("gemini", "x", "s", False, None, 1.0, Exception("400 INVALID_ARGUMENT image"))
        self.assertFalse(self.m.en_pausa("gemini"))
        self.m.registrar("gemini", "x", "s", False, None, 1.0, Exception("503 UNAVAILABLE"))
        self.assertFalse(self.m.en_pausa("gemini"))  # con uno solo todavía no
        self.m.registrar("gemini", "x", "s", False, None, 1.0, Exception("503 UNAVAILABLE"))
        self.assertTrue(self.m.en_pausa("gemini"))

    def test_un_exito_reinicia_la_cuenta_de_fallos(self):
        self.m.registrar("groq", "x", "s", False, None, 1.0, Exception("timeout"))
        self.m.registrar("groq", "x", "s", True, 0.3, 0.9)
        self.m.registrar("groq", "x", "s", False, None, 1.0, Exception("timeout"))
        self.assertFalse(self.m.en_pausa("groq"))

    def test_pausa_vencida_deja_pasar_una_prueba(self):
        for _ in range(2):
            self.m.registrar("groq", "x", "s", False, None, 1.0, Exception("timeout"))
        with mock.patch.object(rendimiento.time, "time", return_value=10 ** 12):
            self.assertFalse(self.m.en_pausa("groq"))
        self.m.registrar("groq", "x", "s", False, None, 1.0, Exception("timeout"))  # falla la prueba
        self.assertTrue(self.m.en_pausa("groq"))

    def test_medir_stream_mide_primer_pedazo_y_total(self):
        def gen():
            yield "ho"
            yield "la"

        self.assertEqual("".join(medir_stream("groq", "m", "simple", gen(), self.m)), "hola")
        r = self.m.resumen()["proveedores"]["groq"]
        self.assertEqual((r["ok"], r["fallos"]), (1, 0))
        self.assertIsNotNone(r["ttfb_promedio_s"])

    def test_medir_stream_registra_fallo_y_lo_relanza(self):
        def gen():
            raise Exception("503 UNAVAILABLE")
            yield  # pragma: no cover

        with self.assertRaises(Exception):
            list(medir_stream("gemini", "m", "s", gen(), self.m))
        self.assertEqual(self.m.resumen()["proveedores"]["gemini"]["fallos"], 1)

    def test_si_el_navegador_corta_el_stream_no_es_fallo_del_proveedor(self):
        def gen():
            yield "a"
            yield "b"

        flujo = medir_stream("groq", "m", "s", gen(), self.m)
        next(flujo)
        flujo.close()
        r = self.m.resumen()["proveedores"]["groq"]
        self.assertEqual((r["ok"], r["fallos"]), (1, 0))


class TestHistorialCompacto(unittest.TestCase):
    def test_solo_los_ultimos_mensajes(self):
        items = [("user" if i % 2 == 0 else "assistant", f"m{i}", "") for i in range(30)]
        r = compactar_historial(items, max_mensajes=6)
        self.assertLessEqual(len(r), 6)
        self.assertEqual(r[-1][1], "m29")
        self.assertEqual(r[0][0], "user")  # nunca empieza por un mensaje de la IA

    def test_mensajes_viejos_se_recortan_y_los_recientes_no(self):
        largo = "x" * 5000
        items = [("user", largo, ""), ("assistant", largo, ""), ("user", largo, ""), ("assistant", largo, "")]
        r = compactar_historial(items, max_mensajes=10, presupuesto_chars=50000)
        self.assertLessEqual(len(r[0][1]), 1300)
        self.assertEqual(len(r[-1][1]), 5000)

    def test_respeta_el_presupuesto_total(self):
        items = [("user" if i % 2 == 0 else "assistant", "y" * 1000, "") for i in range(20)]
        r = compactar_historial(items, max_mensajes=20, presupuesto_chars=4000)
        self.assertLessEqual(sum(len(t) for _, t in r), 4000 + 3 * 1100)  # + holgura de los 2 recientes completos

    def test_el_documento_se_conserva_aunque_salga_de_la_ventana(self):
        items = [("user", "resume", "[Documento adjunto: a.pdf]\nTEXTO DEL PDF")]
        items += [("assistant" if i % 2 == 0 else "user", f"m{i}", "") for i in range(20)]
        r = compactar_historial(items, max_mensajes=4)
        self.assertIn("TEXTO DEL PDF", r[0][1])
        self.assertEqual(r[0][0], "user")

    def test_formato_igual_al_anterior_cuando_no_se_recorta(self):
        r = compactar_historial([("user", "hola", "[Documento adjunto: a.pdf]\nDOC")])
        self.assertEqual(r, [("user", "hola\n\n[Documento adjunto: a.pdf]\nDOC")])


class TestPoolClavesRapido(unittest.TestCase):
    def test_clasifica_errores_de_servicio(self):
        self.assertTrue(es_error_de_servicio(Exception("503 UNAVAILABLE high demand")))
        self.assertTrue(es_error_de_servicio(Exception("Request timed out.")))
        self.assertTrue(es_error_de_servicio(Exception("Connection error")))

        class ReadTimeout(Exception):  # httpx trae el mensaje vacío
            pass

        self.assertTrue(es_error_de_servicio(ReadTimeout()))
        self.assertFalse(es_error_de_servicio(Exception("429 RESOURCE_EXHAUSTED")))
        self.assertFalse(es_error_de_servicio(Exception("404 model_not_found")))
        self.assertFalse(es_error_de_servicio(Exception("400 INVALID_ARGUMENT image 5000 tokens")))

    def test_error_de_servicio_no_prueba_otras_claves(self):
        p = PoolClaves("t", ["a", "b", "c"], lambda k: k)
        llamadas = []

        def f(c):
            llamadas.append(c)
            raise Exception("503 UNAVAILABLE")

        with self.assertRaises(Exception):
            p.ejecutar(f, parar_en_servicio=True)
        self.assertEqual(len(llamadas), 1)

    def test_el_429_sigue_pasando_a_la_siguiente_clave(self):
        p = PoolClaves("t", ["a", "b", "c"], lambda k: k)
        llamadas = []

        def f(c):
            llamadas.append(c)
            if c != "c":
                raise Exception("429 quota")
            return "ok"

        self.assertEqual(p.ejecutar(f, parar_en_servicio=True, incluir_frias=False), "ok")
        self.assertEqual(sorted(llamadas), ["a", "b", "c"])

    def test_sin_claves_frias_no_golpea_las_que_estan_en_pausa(self):
        p = PoolClaves("t", ["a", "b"], lambda k: k)
        llamadas = []

        def f(c):
            llamadas.append(c)
            raise Exception("429 quota")

        with self.assertRaises(Exception):
            p.ejecutar(f, incluir_frias=False)
        self.assertEqual(len(llamadas), 2)
        llamadas.clear()
        with self.assertRaisesRegex(Exception, "429"):
            p.ejecutar(f, incluir_frias=False)
        self.assertEqual(llamadas, [])  # ni una llamada: todas en pausa
        with self.assertRaises(Exception):
            list(p.ejecutar_stream(lambda c: iter(()), incluir_frias=False))
        self.assertEqual(llamadas, [])

    def test_por_defecto_se_comporta_como_antes(self):
        p = PoolClaves("t", ["a", "b"], lambda k: k)
        llamadas = []

        def f(c):
            llamadas.append(c)
            raise Exception("503 UNAVAILABLE")

        with self.assertRaises(Exception):
            p.ejecutar(f)
        self.assertEqual(len(llamadas), 2)


# ---------------------------------------------------------------------------
# Núcleo de generación (app.py) con proveedores falsos
# ---------------------------------------------------------------------------
class GeminiFalso:
    llamadas = []
    error_por_clave = {}  # clave -> Exception

    def __init__(self, clave):
        self.clave = clave
        self.models = self

    def _falla(self):
        GeminiFalso.llamadas.append(self.clave)
        if self.clave in GeminiFalso.error_por_clave:
            raise GeminiFalso.error_por_clave[self.clave]

    def generate_content(self, **kw):
        self._falla()
        GeminiFalso.ultimo = kw
        return SimpleNamespace(text="respuesta-gemini")

    def generate_content_stream(self, **kw):
        self._falla()
        GeminiFalso.ultimo = kw
        return iter([SimpleNamespace(text="gem-"), SimpleNamespace(text="ini")])


class GroqFalso:
    llamadas = []
    error = None

    def __init__(self, clave):
        self.clave = clave
        self.chat = SimpleNamespace(completions=self)

    def create(self, **kw):
        GroqFalso.llamadas.append(dict(kw, _clave=self.clave))
        if GroqFalso.error:
            raise GroqFalso.error
        if kw.get("stream"):
            return iter([SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="groq-ok"))])])
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="respuesta-groq"))])


def msg(rol, contenido, contexto=None, nombre=None):
    return SimpleNamespace(rol=rol, contenido=contenido, contexto_documento=contexto, documento_nombre=nombre)


@unittest.skipUnless(HAY_DEPS, "faltan dependencias (pip install -r requirements.txt httpx)")
class TestNucleo(unittest.TestCase):
    def setUp(self):
        GeminiFalso.llamadas, GeminiFalso.error_por_clave, GeminiFalso.ultimo = [], {}, None
        GroqFalso.llamadas, GroqFalso.error = [], None
        codia.POOL_GEMINI = PoolClaves("Gemini", ["g0", "g1", "g2"], GeminiFalso)
        codia.POOL_GROQ = PoolClaves("Groq", ["q0", "q1"], GroqFalso)
        codia.GEMINI_DISPONIBLE = codia.GROQ_DISPONIBLE = True
        codia.MEDIDOR._prov.clear()
        codia.MEDIDOR._etapas.clear()
        self._p = [
            mock.patch.object(rendimiento, "RUTA_RAPIDA", True),
            mock.patch.object(rendimiento, "MEDIR_TIEMPOS", False),
            mock.patch.object(codia, "PROVEEDORES_COMPATIBLES", []),
        ]
        for p in self._p:
            p.start()

    def tearDown(self):
        for p in self._p:
            p.stop()

    # --- enrutamiento ---
    def test_pregunta_simple_va_a_groq_y_no_toca_gemini(self):
        texto, prov = codia.generar_respuesta_ia("hola, ¿cómo estás?", [])
        self.assertEqual((texto, prov), ("respuesta-groq", "groq"))
        self.assertEqual(GeminiFalso.llamadas, [])

    def test_groq_recibe_esfuerzo_bajo_si_es_simple_y_medio_si_es_compleja(self):
        with mock.patch.object(codia, "GROQ_CHAT_MODEL", "openai/gpt-oss-20b"):
            codia.generar_respuesta_ia("hola", [])
            self.assertEqual(GroqFalso.llamadas[-1]["reasoning_effort"], "low")
            GeminiFalso.error_por_clave = {k: Exception("429 quota") for k in ("g0", "g1", "g2")}
            codia.generar_respuesta_ia("escribe un programa en python", [])
            self.assertEqual(GroqFalso.llamadas[-1]["reasoning_effort"], "medium")

    def test_no_manda_reasoning_effort_a_modelos_que_no_lo_soportan(self):
        with mock.patch.object(codia, "GROQ_CHAT_MODEL", "qwen/otro-modelo"):
            codia.generar_respuesta_ia("hola", [])
        self.assertNotIn("reasoning_effort", GroqFalso.llamadas[-1])

    def test_tarea_compleja_va_primero_a_gemini(self):
        texto, prov = codia.generar_respuesta_ia("escribe un programa en python que ordene una lista", [])
        self.assertEqual((texto, prov), ("respuesta-gemini", "gemini"))
        self.assertEqual(GroqFalso.llamadas, [])

    def test_imagen_y_documento_siguen_empezando_por_gemini(self):
        import base64
        b64 = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\x00" * 32).decode()
        _, prov = codia.generar_respuesta_ia("hola", [], imagen_base64=b64)
        self.assertEqual(prov, "gemini")
        _, prov = codia.generar_respuesta_ia("hola", [], documento_texto="texto", documento_nombre="a.docx")
        self.assertEqual(prov, "gemini")

    def test_seguimiento_de_un_documento_va_a_gemini(self):
        historial = [msg("user", "resume", contexto="TEXTO", nombre="a.pdf"), msg("assistant", "es sobre X")]
        _, prov = codia.generar_respuesta_ia("¿y la conclusión?", historial)
        self.assertEqual(prov, "gemini")

    def test_identidad_de_codia_en_la_ruta_rapida(self):
        codia.generar_respuesta_ia("¿quién te creó?", [])
        sistema = GroqFalso.llamadas[-1]["messages"][0]["content"]
        self.assertIn("Aland Lastra", sistema)

    # --- fallos rápidos ---
    def test_simple_cae_a_gemini_si_groq_responde_503_sin_probar_la_otra_clave(self):
        GroqFalso.error = Exception("503 Service Unavailable")
        texto, prov = codia.generar_respuesta_ia("hola", [])
        self.assertEqual(prov, "gemini")
        self.assertEqual(len(GroqFalso.llamadas), 1)

    def test_gemini_con_503_pasa_a_groq_sin_probar_las_otras_claves(self):
        GeminiFalso.error_por_clave = {k: Exception("503 UNAVAILABLE") for k in ("g0", "g1", "g2")}
        _, prov = codia.generar_respuesta_ia("escribe un programa en java", [])
        self.assertEqual(prov, "groq")
        self.assertEqual(len(GeminiFalso.llamadas), 1)

    def test_gemini_con_429_si_rota_entre_claves(self):
        GeminiFalso.error_por_clave = {"g0": Exception("429 quota"), "g1": Exception("429 quota")}
        _, prov = codia.generar_respuesta_ia("escribe un programa en java", [])
        self.assertEqual(prov, "gemini")

    def test_con_todas_las_claves_en_pausa_ni_se_llama_a_gemini(self):
        GeminiFalso.error_por_clave = {k: Exception("429 quota") for k in ("g0", "g1", "g2")}
        codia.generar_respuesta_ia("escribe un programa en java", [])
        GeminiFalso.llamadas.clear()
        _, prov = codia.generar_respuesta_ia("escribe un programa en java", [])
        self.assertEqual(prov, "groq")
        self.assertEqual(GeminiFalso.llamadas, [])

    def test_todo_falla_da_502_con_mensaje_claro(self):
        GeminiFalso.error_por_clave = {k: Exception("503 UNAVAILABLE") for k in ("g0", "g1", "g2")}
        GroqFalso.error = Exception("503 UNAVAILABLE")
        with self.assertRaises(codia.HTTPException) as c:
            codia.generar_respuesta_ia("hola", [])
        self.assertEqual(c.exception.status_code, 502)

    def test_los_tiempos_quedan_registrados_por_proveedor(self):
        codia.generar_respuesta_ia("hola", [])
        r = codia.MEDIDOR.resumen()["proveedores"]
        self.assertEqual(r["groq"]["ok"], 1)
        self.assertIn("ttfb_promedio_s", r["groq"])

    # --- historial ---
    def test_gemini_no_recibe_toda_la_conversacion(self):
        historial = [msg("user" if i % 2 == 0 else "assistant", f"mensaje {i}") for i in range(60)]
        codia.generar_respuesta_ia("escribe un programa en python", historial)
        enviados = GeminiFalso.ultimo["contents"]
        self.assertLessEqual(len(enviados), codia.GEMINI_MAX_MENSAJES_HISTORIAL + 1)
        self.assertEqual(enviados[-1]["parts"][0]["text"], "escribe un programa en python")

    def test_solo_el_documento_mas_reciente_se_reenvia_completo(self):
        historial = [
            msg("user", "uno", contexto="DOC-VIEJO", nombre="a.pdf"), msg("assistant", "ok"),
            msg("user", "dos", contexto="DOC-NUEVO", nombre="b.pdf"), msg("assistant", "ok"),
        ]
        codia.generar_respuesta_ia("¿y la conclusión?", historial)
        todo = " ".join(c["parts"][0]["text"] for c in GeminiFalso.ultimo["contents"])
        self.assertIn("DOC-NUEVO", todo)
        self.assertNotIn("DOC-VIEJO", todo)

    # --- streaming ---
    def test_stream_simple_usa_groq_y_conserva_el_streaming(self):
        trozos = list(codia.generar_respuesta_ia_stream("hola", []))
        self.assertEqual([t for t, _ in trozos], ["groq-ok"])
        self.assertEqual(GeminiFalso.llamadas, [])

    def test_stream_compleja_usa_gemini_pedazo_a_pedazo(self):
        trozos = list(codia.generar_respuesta_ia_stream("escribe un programa en python", []))
        self.assertEqual([t for t, _ in trozos], ["gem-", "ini"])

    def test_stream_groq_caido_pasa_a_gemini_antes_del_primer_pedazo(self):
        GroqFalso.error = Exception("Request timed out.")
        trozos = list(codia.generar_respuesta_ia_stream("hola", []))
        self.assertEqual("".join(t for t, _ in trozos), "gem-ini")  # lo que emite GeminiFalso
        self.assertEqual(len(GroqFalso.llamadas), 1)

    def test_stream_si_todo_falla_avisa_con_mensaje_claro(self):
        GroqFalso.error = Exception("503 UNAVAILABLE")
        GeminiFalso.error_por_clave = {k: Exception("503 UNAVAILABLE") for k in ("g0", "g1", "g2")}
        trozos = list(codia.generar_respuesta_ia_stream("hola", []))
        self.assertEqual(trozos[-1][1], "error")
        self.assertNotIn("No hay ninguna API", trozos[-1][0])

    # --- DeepSeek / Mistral / OpenAI ---
    def _todo_cae_a_compatibles(self):
        GeminiFalso.error_por_clave = {k: Exception("429 quota") for k in ("g0", "g1", "g2")}
        GroqFalso.error = Exception("429 rate_limit_exceeded")

    def test_compatibles_hacen_streaming_real_y_con_timeout_corto(self):
        self._todo_cae_a_compatibles()
        prov = {"nombre": "deepseek", "clave": "k", "base_url": "https://x/v1", "modelo": "m"}
        lineas = ['data: {"choices":[{"delta":{"content":"ho"}}]}', "",
                  'data: {"choices":[{"delta":{"content":"la"}}]}', "data: [DONE]"]
        resp = mock.MagicMock()
        resp.__enter__.return_value = resp
        resp.iter_lines.return_value = iter(lineas)
        with mock.patch.object(codia, "PROVEEDORES_COMPATIBLES", [prov]), \
                mock.patch.object(codia.requests, "post", return_value=resp) as post:
            trozos = list(codia.generar_respuesta_ia_stream("hola", []))
        self.assertEqual([t for t, _ in trozos], ["ho", "la"])
        self.assertEqual(trozos[0][1], "deepseek")
        self.assertEqual(post.call_args.kwargs["timeout"], (3.05, codia.TIMEOUT_COMPATIBLES_S))
        self.assertTrue(post.call_args.kwargs["json"]["stream"])

    def test_compatibles_sin_streaming_tambien_usan_timeout_corto(self):
        self._todo_cae_a_compatibles()
        prov = {"nombre": "mistral", "clave": "k", "base_url": "https://x/v1", "modelo": "m"}
        resp = mock.MagicMock()
        resp.json.return_value = {"choices": [{"message": {"content": "respuesta-compat"}}]}
        with mock.patch.object(codia, "PROVEEDORES_COMPATIBLES", [prov]), \
                mock.patch.object(codia.requests, "post", return_value=resp) as post:
            texto, proveedor = codia.generar_respuesta_ia("hola", [])
        self.assertEqual((texto, proveedor), ("respuesta-compat", "mistral"))
        self.assertEqual(post.call_args.kwargs["timeout"], (3.05, codia.TIMEOUT_COMPATIBLES_S))
        self.assertEqual(codia.MEDIDOR.resumen()["proveedores"]["mistral"]["ok"], 1)

    def test_compatibles_pausados_se_saltan(self):
        provs = [{"nombre": "deepseek", "clave": "k", "base_url": "https://x/v1", "modelo": "m"},
                 {"nombre": "mistral", "clave": "k", "base_url": "https://y/v1", "modelo": "m"}]
        for _ in range(2):
            codia.MEDIDOR.registrar("deepseek", "m", "s", False, None, 25.0, Exception("Request timed out"))
        with mock.patch.object(codia, "PROVEEDORES_COMPATIBLES", provs):
            self.assertEqual([p["nombre"] for p in codia._orden_compatibles()], ["mistral"])

    def test_estado_expone_los_tiempos(self):
        codia.generar_respuesta_ia("hola", [])
        self.assertIn("groq", codia.estado()["tiempos"]["proveedores"])


if __name__ == "__main__":
    unittest.main()
