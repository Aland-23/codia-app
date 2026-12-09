"""Pruebas de imágenes, documentos y ejecución de código (sin llamar a ninguna API real).
Ejecutar:  cd backend && python -m unittest discover tests -v
"""
import base64
import io
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test2.db"
os.environ.setdefault("CODIA_RUTA_RAPIDA", "0")
for k in list(os.environ):
    if k.startswith(("GEMINI_API_KEY", "GROQ_API_KEY")):
        del os.environ[k]
os.environ["GEMINI_API_KEYS"] = "g0"
os.environ["GROQ_API_KEYS"] = "q0"
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

try:
    import app as codia  # noqa: E402
    from docx import Document  # noqa: E402
    HAY_DEPS = True
except ImportError:
    HAY_DEPS = False
from claves import PoolClaves  # noqa: E402


# ---------- utilidades para fabricar archivos de prueba ----------
def png_minimo() -> bytes:
    return base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
    )


def jpeg_falso() -> bytes:
    return b"\xff\xd8\xff\xe0" + b"\x00" * 64


def pdf_minimo(paginas):
    """PDF válido escrito a mano, con una línea de texto por página."""
    objs, kids = [], []
    n_pag = len(paginas)
    # 1 catálogo, 2 páginas, 3 fuente, luego (página, contenido) por cada página
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(None)  # se rellena al final
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    for i, texto in enumerate(paginas):
        id_pag, id_cont = 4 + 2 * i, 5 + 2 * i
        kids.append(f"{id_pag} 0 R")
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Contents {id_cont} 0 R "
            f"/Resources << /Font << /F1 3 0 R >> >> >>".encode()
        )
        flujo = f"BT /F1 12 Tf 20 100 Td ({texto}) Tj ET".encode()
        objs.append(b"<< /Length %d >>\nstream\n" % len(flujo) + flujo + b"\nendstream")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {n_pag} >>".encode()
    out, offs = bytearray(b"%PDF-1.4\n"), []
    for i, o in enumerate(objs, start=1):
        offs.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for o in offs:
        out += f"{o:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return bytes(out)


def docx_con_tabla() -> bytes:
    d = Document()
    d.add_paragraph("Enunciado de la tarea")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "Nombre", "Nota"
    t.cell(1, 0).text, t.cell(1, 1).text = "Ana", "9"
    d.add_paragraph("Fin del documento")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _bytes_de_parte(parte):
    """Bytes de un Part de google-genai (SDK real: .inline_data.data; stub: .data)."""
    inline = getattr(parte, "inline_data", None)
    return inline.data if inline is not None else getattr(parte, "data", None)


def _mime_de_parte(parte):
    inline = getattr(parte, "inline_data", None)
    return inline.mime_type if inline is not None else getattr(parte, "mime_type", None)


# ---------- clientes falsos ----------
class GeminiFalso:
    ultimo_contenido = None
    error = None  # si se pone, generate_content / stream lanzan esto

    def __init__(self, clave):
        self.models = self

    def generate_content(self, **kw):
        GeminiFalso.ultimo_contenido = kw["contents"]
        if GeminiFalso.error:
            raise GeminiFalso.error
        return SimpleNamespace(text="respuesta de gemini")

    def generate_content_stream(self, **kw):
        GeminiFalso.ultimo_contenido = kw["contents"]
        if GeminiFalso.error:
            raise GeminiFalso.error
        return iter([SimpleNamespace(text="hola "), SimpleNamespace(text="gemini")])


class GroqFalso:
    """modelos_que_fallan: lanza 404 para esos modelos; los demás responden."""
    modelos_que_fallan = set()
    llamadas = []

    def __init__(self, clave):
        self.chat = SimpleNamespace(completions=self)

    def create(self, **kw):
        GroqFalso.llamadas.append(kw)
        if kw["model"] in GroqFalso.modelos_que_fallan:
            raise Exception(f"Error code: 404 - model_not_found {kw['model']}")
        contenido = f"<think>razono...</think>respuesta de {kw['model']}"
        if kw.get("stream"):
            return iter([SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="groq-texto"))])])
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=contenido))])


def msg(rol, contenido, contexto=None, nombre=None):
    return SimpleNamespace(rol=rol, contenido=contenido, contexto_documento=contexto, documento_nombre=nombre)


@unittest.skipUnless(HAY_DEPS, "faltan dependencias (pip install -r requirements.txt)")
class TestDocumentos(unittest.TestCase):
    def test_docx_incluye_tablas_en_orden(self):
        t = codia.extraer_texto_documento(docx_con_tabla(), "", "tarea.docx")
        self.assertIn("Enunciado de la tarea", t)
        self.assertIn("Nombre | Nota", t)
        self.assertIn("Ana | 9", t)
        self.assertLess(t.index("Enunciado"), t.index("Ana | 9"))
        self.assertLess(t.index("Ana | 9"), t.index("Fin del documento"))

    def test_pdf_con_marcadores_de_pagina(self):
        t = codia.extraer_texto_documento(pdf_minimo(["Hola mundo", "Segunda pagina"]), "application/pdf", "a.pdf")
        self.assertIn("Página 1", t)
        self.assertIn("Hola mundo", t)
        self.assertIn("Segunda pagina", t)

    def test_pdf_sin_texto_avisa(self):
        t = codia.extraer_texto_documento(pdf_minimo([""]), "application/pdf", "escaneado.pdf")
        self.assertTrue(t.startswith("[El documento no tiene texto"))

    def test_archivo_corrupto_no_revienta(self):
        t = codia.extraer_texto_documento(b"esto no es un pdf", "application/pdf", "x.pdf")
        self.assertTrue(t.startswith("[No se pudo leer"))

    def test_trunca_documentos_largos(self):
        t = codia.extraer_texto_documento(pdf_minimo(["a" * 50] * 3), "application/pdf", "a.pdf", max_caracteres=60)
        self.assertIn("truncado", t)

    def test_historial_vuelve_a_incluir_el_documento(self):
        m = msg("user", "¿qué dice?", contexto="TEXTO DEL DOC", nombre="tarea.pdf")
        self.assertIn("TEXTO DEL DOC", codia._texto_historial(m))
        self.assertIn("tarea.pdf", codia._texto_historial(m))
        self.assertEqual(codia._texto_historial(msg("assistant", "hola")), "hola")
        self.assertEqual(len(codia._texto_historial(m, 4)), len("¿qué dice?\n\n[Documento adjunto: tarea.pdf]\n") + 4)


@unittest.skipUnless(HAY_DEPS, "faltan dependencias (pip install -r requirements.txt)")
class TestImagenes(unittest.TestCase):
    def test_mime_por_bytes_no_por_lo_que_diga_el_navegador(self):
        self.assertEqual(codia.mime_de_imagen(png_minimo(), "image/jpeg"), "image/png")
        self.assertEqual(codia.mime_de_imagen(jpeg_falso(), ""), "image/jpeg")
        self.assertEqual(codia.mime_de_imagen(b"RIFF\x00\x00\x00\x00WEBPVP8 ", None), "image/webp")
        self.assertEqual(codia.mime_de_imagen(b"GIF89a....", None), "image/gif")
        self.assertEqual(codia.mime_de_imagen(b"\x00\x00\x00\x18ftypheic....", None), "image/heic")
        self.assertEqual(codia.mime_de_imagen(b"????", "image/avif"), "image/avif")
        self.assertEqual(codia.mime_de_imagen(b"????", None), "image/jpeg")

    def test_adjunto_base64_con_prefijo_data(self):
        b64 = "data:image/png;base64," + base64.b64encode(png_minimo()).decode()
        self.assertEqual(codia._decodificar_adjunto(b64, "x"), png_minimo())

    def test_adjunto_vacio_o_enorme_se_rechaza(self):
        with self.assertRaises(codia.HTTPException) as c:
            codia._decodificar_adjunto("", "inválido")
        self.assertEqual(c.exception.status_code, 400)
        enorme = base64.b64encode(b"0" * (codia.MAX_BYTES_ADJUNTO + 1)).decode()
        with self.assertRaises(codia.HTTPException) as c:
            codia._decodificar_adjunto(enorme, "inválido")
        self.assertEqual(c.exception.status_code, 413)

    def test_quitar_pensamiento(self):
        self.assertEqual(codia._quitar_pensamiento("<think>a\nb</think>\nHola"), "Hola")
        self.assertEqual(codia._quitar_pensamiento("razono...</think>Hola"), "Hola")
        self.assertEqual(codia._quitar_pensamiento("Hola"), "Hola")


@unittest.skipUnless(HAY_DEPS, "faltan dependencias (pip install -r requirements.txt)")
class TestIA(unittest.TestCase):
    def setUp(self):
        GeminiFalso.ultimo_contenido, GeminiFalso.error = None, None
        GroqFalso.modelos_que_fallan, GroqFalso.llamadas = set(), []
        codia.POOL_GEMINI = PoolClaves("Gemini", ["g0"], GeminiFalso)
        codia.POOL_GROQ = PoolClaves("Groq", ["q0"], GroqFalso)
        codia.GEMINI_DISPONIBLE = codia.GROQ_DISPONIBLE = True
        self.b64 = base64.b64encode(png_minimo()).decode()

    def test_gemini_recibe_la_imagen_como_bytes_reales(self):
        """El bug original: el base64 viajaba como TEXTO y Gemini recibía basura."""
        texto, prov = codia.generar_respuesta_ia("¿qué ves?", [], imagen_base64=self.b64, imagen_mime="image/jpeg")
        self.assertEqual((texto, prov), ("respuesta de gemini", "gemini"))
        ultimo = GeminiFalso.ultimo_contenido[-1]
        partes_con_datos = [p for p in ultimo.parts if _bytes_de_parte(p) is not None]
        self.assertEqual(len(partes_con_datos), 1)
        self.assertIsInstance(_bytes_de_parte(partes_con_datos[0]), bytes)
        self.assertEqual(_bytes_de_parte(partes_con_datos[0]), png_minimo())      # bytes de verdad, no el texto base64
        self.assertEqual(_mime_de_parte(partes_con_datos[0]), "image/png")        # MIME corregido por los bytes

    def test_gemini_recibe_el_pdf_completo(self):
        pdf = pdf_minimo(["hola"])
        codia.generar_respuesta_ia("resume", [], documento_texto="texto", documento_nombre="a.pdf", documento_pdf=pdf)
        partes = GeminiFalso.ultimo_contenido[-1].parts
        self.assertTrue(any(_bytes_de_parte(p) == pdf and _mime_de_parte(p) == "application/pdf" for p in partes))

    def test_docx_va_como_texto_a_gemini(self):
        codia.generar_respuesta_ia("resume", [], documento_texto="CONTENIDO WORD", documento_nombre="t.docx")
        enviado = GeminiFalso.ultimo_contenido[-1]["parts"][0]["text"]
        self.assertIn("CONTENIDO WORD", enviado)
        self.assertIn("t.docx", enviado)

    def test_turnos_siguientes_conservan_el_documento(self):
        historial = [msg("user", "resume", contexto="TEXTO DEL PDF", nombre="a.pdf"), msg("assistant", "es sobre X")]
        codia.generar_respuesta_ia("¿y la conclusión?", historial)
        primero = GeminiFalso.ultimo_contenido[0]["parts"][0]["text"]
        self.assertIn("TEXTO DEL PDF", primero)

    def test_sin_adjuntos_el_formato_no_cambia(self):
        codia.generar_respuesta_ia("hola", [msg("user", "a"), msg("assistant", "b")])
        self.assertEqual(GeminiFalso.ultimo_contenido[-1], {"role": "user", "parts": [{"text": "hola"}]})

    def test_si_gemini_falla_con_imagen_groq_la_ve(self):
        GeminiFalso.error = Exception("400 INVALID_ARGUMENT Unable to process input image")
        texto, prov = codia.generar_respuesta_ia("¿qué ves?", [], imagen_base64=self.b64, imagen_mime="image/png")
        self.assertEqual(prov, "groq")
        self.assertEqual(texto, f"respuesta de {codia.GROQ_VISION_MODELS[0]}")  # sin el <think>
        contenido = GroqFalso.llamadas[0]["messages"][-1]["content"]
        self.assertTrue(any(p.get("type") == "image_url" and p["image_url"]["url"].startswith("data:image/png;base64,") for p in contenido))

    def test_visión_groq_salta_modelos_retirados(self):
        GeminiFalso.error = Exception("429 RESOURCE_EXHAUSTED")
        GroqFalso.modelos_que_fallan = set(codia.GROQ_VISION_MODELS[:-1])
        texto, _ = codia.generar_respuesta_ia("x", [], imagen_base64=self.b64)
        self.assertEqual(texto, f"respuesta de {codia.GROQ_VISION_MODELS[-1]}")

    def test_si_ninguna_visión_responde_avisa_en_vez_de_inventar(self):
        GeminiFalso.error = Exception("429 RESOURCE_EXHAUSTED")
        GroqFalso.modelos_que_fallan = set(codia.GROQ_VISION_MODELS)
        texto, prov = codia.generar_respuesta_ia("x", [], imagen_base64=self.b64)
        self.assertEqual(prov, "groq")
        modelo_texto = GroqFalso.llamadas[-1]
        self.assertEqual(modelo_texto["model"], codia.GROQ_CHAT_MODEL)
        self.assertIn("no pudiste verla", modelo_texto["messages"][-1]["content"])

    def test_groq_texto_recibe_el_documento_recortado(self):
        GeminiFalso.error = Exception("429 RESOURCE_EXHAUSTED")
        codia.generar_respuesta_ia("resume", [], documento_texto="z" * 20000, documento_nombre="a.pdf")
        enviado = GroqFalso.llamadas[-1]["messages"][-1]["content"]
        self.assertLessEqual(enviado.count("z"), codia.MAX_CARACTERES_DOCUMENTO_GROQ)

    def test_stream_con_imagen_y_gemini_caido_usa_visión_groq(self):
        GeminiFalso.error = Exception("429 RESOURCE_EXHAUSTED")
        trozos = list(codia.generar_respuesta_ia_stream("¿qué ves?", [], imagen_base64=self.b64))
        self.assertEqual("".join(t for t, _ in trozos), f"respuesta de {codia.GROQ_VISION_MODELS[0]}")
        self.assertGreater(len(trozos), 0)

    def test_stream_normal_con_imagen(self):
        trozos = list(codia.generar_respuesta_ia_stream("¿qué ves?", [], imagen_base64=self.b64))
        self.assertEqual("".join(t for t, _ in trozos), "hola gemini")
        partes = GeminiFalso.ultimo_contenido[-1].parts
        self.assertTrue(any(_bytes_de_parte(p) == png_minimo() for p in partes))


@unittest.skipUnless(HAY_DEPS, "faltan dependencias (pip install -r requirements.txt)")
class TestEjecutarCodigo(unittest.TestCase):
    def setUp(self):
        codia._judge0_idiomas.update({"datos": None, "hasta": 0.0})

    def _resp(self, codigo=200, json=None):
        return SimpleNamespace(status_code=codigo, text=str(json), json=lambda: json, raise_for_status=lambda: None)

    def _codificar(self, estado=3, **campos):
        d = {"status": {"id": estado, "description": "Estado de prueba"}}
        for k, v in campos.items():
            d[k] = base64.b64encode(v.encode()).decode() + "\n"  # Judge0 mete saltos de línea en su base64
        return d

    def test_resultados_de_judge0(self):
        f = codia._resultado_judge0
        c = self._codificar
        self.assertEqual(f(c(stdout="hola\n")), ("hola\n", ""))
        # avisos por stderr con ejecución correcta -> NO son un error
        self.assertEqual(f(c(stdout="ok\n", stderr="DeprecationWarning")), ("ok\nDeprecationWarning", ""))
        self.assertEqual(f(c(11, stderr="Traceback...\nNameError: x")), ("", "Traceback...\nNameError: x"))
        self.assertEqual(f(c(6, compile_output="Main.java:3: error")), ("", "Main.java:3: error"))
        salida_tle, error_tle = f(c(5, stdout="x"))
        self.assertEqual(salida_tle, "x")
        self.assertIn("Tiempo límite", error_tle)
        self.assertEqual(f(c(11, message="Exited with error status 1"))[1], "Exited with error status 1")
        with self.assertRaises(RuntimeError):
            f(c(13, message="falló"))

    def test_java_renombra_la_clase_principal(self):
        j = "public class Calculadora {\n  static int dos() { return 2; }\n  public static void main(String[] a){ System.out.println(Calculadora.dos()); }\n}"
        r = codia._preparar_java(j)
        self.assertIn("public class Main", r)
        self.assertNotIn("Calculadora", r)
        self.assertEqual(codia._preparar_java("class Main { public static void main(String[] a){} }"), "class Main { public static void main(String[] a){} }")
        # clase anidada antes de main: se renombra la pública, no la anidada
        anidada = "public class App { static class P {} public static void main(String[] a){ new P(); } }"
        r2 = codia._preparar_java(anidada)
        self.assertIn("public class Main", r2)
        self.assertIn("static class P", r2)

    def test_id_de_lenguaje_prefiere_la_version_mas_nueva(self):
        langs = [
            {"id": 70, "name": "Python (2.7.17)"}, {"id": 71, "name": "Python (3.8.1)"},
            {"id": 109, "name": "Python (3.13.2)"}, {"id": 89, "name": "Multi-file program"},
            {"id": 62, "name": "Java (OpenJDK 13.0.1)"}, {"id": 91, "name": "Java (JDK 17.0.6)"},
            {"id": 96, "name": "JavaFX (JDK 17.0.6, OpenJFX 22.0.2)"},
        ]
        with mock.patch.object(codia.requests, "get", return_value=self._resp(json=langs)):
            self.assertEqual(codia._judge0_id_y_nombre("python"), (109, "Python (3.13.2)"))
            self.assertEqual(codia._judge0_id_y_nombre("java")[0], 91)

    def test_id_de_respaldo_si_languages_falla(self):
        with mock.patch.object(codia.requests, "get", side_effect=Exception("sin red")):
            self.assertEqual(codia._judge0_id_y_nombre("python")[0], 71)
            self.assertEqual(codia._judge0_id_y_nombre("cpp")[0], 54)

    def test_flujo_completo_judge0_con_cola(self):
        respuestas_get = [
            self._resp(json={"status": {"id": 1}}),                                  # en cola
            self._resp(json={"status": {"id": 2}}),                                  # ejecutando
            self._resp(json=self._codificar(stdout="Hola, Ana\n")),                  # listo
        ]
        enviados = {}

        def fake_post(url, params=None, json=None, headers=None, timeout=None):
            enviados.update(url=url, params=params, json=json)
            return self._resp(201, {"token": "abc-123"})

        def fake_get(url, params=None, headers=None, timeout=None):
            if url.endswith("/languages"):
                return self._resp(json=[{"id": 109, "name": "Python (3.13.2)"}])
            return respuestas_get.pop(0)

        with mock.patch.object(codia.requests, "post", side_effect=fake_post), \
             mock.patch.object(codia.requests, "get", side_effect=fake_get), \
             mock.patch.object(codia.time, "sleep", lambda s: None):
            (salida, error), nombre = codia._ejecutar_judge0("python", "print('Hola, ' + input())", "Ana")
        self.assertEqual((salida, error, nombre), ("Hola, Ana\n", "", "Python (3.13.2)"))
        self.assertEqual(enviados["json"]["language_id"], 109)
        self.assertEqual(base64.b64decode(enviados["json"]["source_code"]).decode(), "print('Hola, ' + input())")
        self.assertEqual(base64.b64decode(enviados["json"]["stdin"]).decode(), "Ana")
        self.assertEqual(respuestas_get, [])

    def test_endpoint_usa_judge0_y_cae_a_error_claro(self):
        sol = SimpleNamespace(lenguaje="py", codigo="print(1)", stdin="")
        with mock.patch.object(codia, "_ejecutar_judge0", return_value=(("1\n", ""), "Python (3.13.2)")):
            r = codia.ejecutar_codigo(sol)
        self.assertEqual((r.salida, r.error, r.lenguaje_usado, r.motor), ("1\n", "", "python", "judge0"))
        with mock.patch.object(codia, "_ejecutar_judge0", side_effect=Exception("429 Too Many Requests")):
            with self.assertRaises(codia.HTTPException) as c:
                codia.ejecutar_codigo(sol)
        self.assertEqual(c.exception.status_code, 502)
        self.assertIn("judge0", c.exception.detail)

    def test_piston_publico_ya_no_se_intenta_sin_clave(self):
        self.assertFalse(codia._piston_configurado())  # la API pública exige autorización desde feb-2026

    def test_lenguaje_no_soportado_y_codigo_enorme(self):
        with self.assertRaises(codia.HTTPException) as c:
            codia.ejecutar_codigo(SimpleNamespace(lenguaje="brainfuck", codigo="+", stdin=""))
        self.assertEqual(c.exception.status_code, 400)
        with self.assertRaises(codia.HTTPException) as c:
            codia.ejecutar_codigo(SimpleNamespace(lenguaje="python", codigo="x" * (codia.MAX_CARACTERES_CODIGO + 1), stdin=""))
        self.assertEqual(c.exception.status_code, 413)


class _BDFalsa:
    """Sesión mínima: guarda lo que se le agrega y devuelve un historial fijo."""
    def __init__(self, historial=()):
        self.agregados, self.historial = [], list(historial)

    def query(self, *_):
        return self

    def filter(self, *_):
        return self

    def order_by(self, *_):
        return self

    def all(self):
        return self.historial

    def add(self, obj):
        self.agregados.append(obj)

    def commit(self):
        pass


@unittest.skipUnless(HAY_DEPS, "faltan dependencias (pip install -r requirements.txt)")
class TestPrepararMensaje(unittest.TestCase):
    def setUp(self):
        codia.GEMINI_DISPONIBLE = True
        self.guardados = {}
        self._p = mock.patch.object(codia, "guardar_archivo", lambda n, d: self.guardados.__setitem__(n, d))
        self._p.start()
        self.conv = SimpleNamespace(id=1, titulo="Nuevo chat")

    def tearDown(self):
        self._p.stop()

    def _sol(self, **kw):
        base = dict(mensaje="hola", imagen_base64=None, imagen_mime=None,
                    documento_base64=None, documento_mime=None, documento_nombre=None)
        base.update(kw)
        return SimpleNamespace(**base)

    def test_imagen_se_guarda_con_extension_y_mime_reales(self):
        b64 = base64.b64encode(png_minimo()).decode()
        db = _BDFalsa()
        msj, hist, adj = codia._preparar_mensaje_usuario(self._sol(imagen_base64=b64, imagen_mime="image/jpeg"), self.conv, db)
        self.assertEqual(adj["imagen_mime"], "image/png")                 # el navegador dijo jpeg, los bytes dicen png
        self.assertEqual(adj["imagen_base64"], b64)
        self.assertTrue(list(self.guardados)[0].endswith(".png"))
        self.assertTrue(db.agregados[0].imagen_url.endswith(".png"))
        self.assertEqual(msj, "hola")

    def test_pdf_guarda_texto_para_turnos_siguientes_y_manda_pdf_a_gemini(self):
        pdf = pdf_minimo(["Contenido importante"])
        db = _BDFalsa()
        _, _, adj = codia._preparar_mensaje_usuario(
            self._sol(documento_base64=base64.b64encode(pdf).decode(), documento_mime="application/pdf", documento_nombre="t.pdf"),
            self.conv, db)
        self.assertEqual(adj["documento_pdf"], pdf)
        self.assertIn("Contenido importante", adj["documento_texto"])
        guardado = db.agregados[0]
        self.assertIn("Contenido importante", guardado.contexto_documento)
        self.assertEqual(guardado.documento_nombre, "t.pdf")
        self.assertTrue(list(self.guardados)[0].endswith(".pdf"))

    def test_docx_no_manda_pdf_pero_si_su_texto(self):
        _, _, adj = codia._preparar_mensaje_usuario(
            self._sol(documento_base64=base64.b64encode(docx_con_tabla()).decode(), documento_nombre="t.docx"),
            self.conv, _BDFalsa())
        self.assertNotIn("documento_pdf", adj)
        self.assertIn("Ana | 9", adj["documento_texto"])

    def test_pdf_sin_gemini_no_adjunta_el_pdf(self):
        codia.GEMINI_DISPONIBLE = False
        _, _, adj = codia._preparar_mensaje_usuario(
            self._sol(documento_base64=base64.b64encode(pdf_minimo(["x"])).decode(), documento_nombre="a.pdf"),
            self.conv, _BDFalsa())
        self.assertNotIn("documento_pdf", adj)

    def test_documento_ilegible_no_se_guarda_como_contexto(self):
        db = _BDFalsa()
        _, _, adj = codia._preparar_mensaje_usuario(
            self._sol(documento_base64=base64.b64encode(b"basura").decode(), documento_nombre="roto.pdf"),
            self.conv, db)
        self.assertTrue(adj["documento_texto"].startswith("[No se pudo leer"))   # la IA sí se entera
        self.assertIsNone(db.agregados[0].contexto_documento)                   # pero no queda en el historial

    def test_base64_invalido_da_400_claro(self):
        with self.assertRaises(codia.HTTPException) as c:
            codia._preparar_mensaje_usuario(self._sol(imagen_base64="@@@no-es-base64@@@"), self.conv, _BDFalsa())
        self.assertEqual(c.exception.status_code, 400)
        self.assertIn("imagen", c.exception.detail)

    def test_titulo_de_la_conversacion(self):
        codia._preparar_mensaje_usuario(self._sol(mensaje="Explícame los punteros en C por favor"), self.conv, _BDFalsa())
        self.assertEqual(self.conv.titulo, "Explícame los punteros en C po...")


if __name__ == "__main__":
    unittest.main()
