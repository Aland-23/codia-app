"""
CodIA - Mediciones de tiempo, enrutamiento por complejidad y compactación de historial.

Solo usa la biblioteca estándar (y claves.py), así que se puede probar sin
instalar FastAPI ni los SDK de IA.

Qué hace:
  1) MEDIDOR: registra cuánto tarda cada proveedor (tiempo hasta el primer
     pedazo de texto y tiempo total), cuántas veces falla y por qué. Imprime una
     línea por llamada en la terminal y expone un resumen para /api/estado.
  2) Disyuntor sencillo: si un proveedor falla DOS veces seguidas por timeout o
     error 5xx, se pasa al final de la fila durante 60 s (no se descarta del
     todo: si es el único, se sigue intentando).
  3) clasificar_consulta(): decide si una pregunta es "simple", "compleja" o
     "multimodal" (imagen/documento) con reglas baratas, SIN llamar a ningún modelo.
  4) orden_proveedores(): según esa ruta, devuelve en qué orden probar los
     proveedores. Se prueban de uno en uno; nunca en paralelo.
  5) compactar_historial(): recorta el historial que se manda a Gemini.

Variables de entorno (todas opcionales):
  CODIA_MEDIR_TIEMPOS=1        imprime una línea por llamada (0 para silenciar)
  CODIA_RUTA_RAPIDA=1          preguntas simples -> primero el proveedor rápido (0 = como antes)
  CODIA_SIMPLE_MAX_CHARS=300   largo máximo de una pregunta "simple"
  CODIA_FALLOS_PARA_PAUSAR=2   fallos de servicio seguidos antes de pausar un proveedor
  CODIA_PAUSA_PROVEEDOR_S=60   segundos que dura esa pausa
"""
import os
import re
import threading
import time
import unicodedata
from collections import deque
from typing import Dict, List, Optional, Sequence, Tuple

from claves import clasificar_error, es_error_de_servicio


def _entorno_bool(nombre: str, defecto: bool) -> bool:
    valor = os.getenv(nombre)
    if valor is None or not valor.strip():
        return defecto
    return valor.strip().lower() not in ("0", "false", "no", "off")


MEDIR_TIEMPOS = _entorno_bool("CODIA_MEDIR_TIEMPOS", True)
RUTA_RAPIDA = _entorno_bool("CODIA_RUTA_RAPIDA", True)
SIMPLE_MAX_CHARS = int(os.getenv("CODIA_SIMPLE_MAX_CHARS", "300"))
FALLOS_PARA_PAUSAR = int(os.getenv("CODIA_FALLOS_PARA_PAUSAR", "2"))
PAUSA_PROVEEDOR_S = float(os.getenv("CODIA_PAUSA_PROVEEDOR_S", "60"))


# ---------------------------------------------------------------------------
# 1) Medidor de tiempos por proveedor
# ---------------------------------------------------------------------------
class Medidor:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._prov: Dict[str, dict] = {}
        self._etapas: Dict[str, dict] = {}

    def _estado(self, proveedor: str) -> dict:
        if proveedor not in self._prov:
            self._prov[proveedor] = {
                "llamadas": 0, "ok": 0, "fallos": 0,
                "ewma_ttfb": None, "ttfb_recientes": deque(maxlen=50),
                "ultimo_ttfb": None, "ultimo_total": None, "ultimo_modelo": "",
                "ultimo_error": "", "fallos_seguidos": 0, "pausado_hasta": 0.0,
            }
        return self._prov[proveedor]

    def registrar(self, proveedor: str, modelo: str, ruta: str, ok: bool,
                  ttfb: Optional[float], total: float, error=None, chars: int = 0) -> None:
        with self._lock:
            e = self._estado(proveedor)
            e["llamadas"] += 1
            e["ultimo_total"] = round(total, 3)
            e["ultimo_modelo"] = modelo
            if ok:
                e["ok"] += 1
                e["fallos_seguidos"] = 0
                if ttfb is not None:
                    e["ultimo_ttfb"] = round(ttfb, 3)
                    e["ttfb_recientes"].append(ttfb)
                    e["ewma_ttfb"] = ttfb if e["ewma_ttfb"] is None else 0.7 * e["ewma_ttfb"] + 0.3 * ttfb
            else:
                e["fallos"] += 1
                e["ultimo_error"] = str(error)[:160] if error is not None else ""
                # Solo los fallos de SERVICIO (timeout, 5xx, sin conexión) cuentan para
                # pausar al proveedor. Un 429 ya lo maneja el pool de claves, y un 400
                # (imagen inválida, etc.) no es culpa del proveedor.
                if error is not None and es_error_de_servicio(error):
                    e["fallos_seguidos"] += 1
                    if e["fallos_seguidos"] >= FALLOS_PARA_PAUSAR:
                        e["pausado_hasta"] = time.time() + PAUSA_PROVEEDOR_S
        if MEDIR_TIEMPOS:
            ttfb_txt = f"{ttfb:.2f}s" if ttfb is not None else "-"
            if ok:
                print(f"[CodIA][tiempo] ruta={ruta or '-'} proveedor={proveedor} modelo={modelo} "
                      f"ttfb={ttfb_txt} total={total:.2f}s chars={chars} ok", flush=True)
            else:
                tipo = clasificar_error(error) if error is not None else "otro"
                print(f"[CodIA][tiempo] ruta={ruta or '-'} proveedor={proveedor} modelo={modelo} "
                      f"total={total:.2f}s FALLO({tipo}) {str(error)[:120]}", flush=True)

    def registrar_etapa(self, nombre: str, segundos: float) -> None:
        with self._lock:
            e = self._etapas.setdefault(nombre, {"n": 0, "ewma": None, "ultimo": None})
            e["n"] += 1
            e["ultimo"] = round(segundos, 3)
            e["ewma"] = segundos if e["ewma"] is None else 0.7 * e["ewma"] + 0.3 * segundos
        if MEDIR_TIEMPOS:
            print(f"[CodIA][tiempo] etapa={nombre} {segundos:.2f}s", flush=True)

    def en_pausa(self, proveedor: str) -> bool:
        with self._lock:
            e = self._prov.get(proveedor)
            if not e or not e["pausado_hasta"]:
                return False
            if time.time() < e["pausado_hasta"]:
                return True
            # Pausa terminada: deja pasar UNA prueba; si falla otra vez, vuelve a pausarse.
            e["pausado_hasta"] = 0.0
            e["fallos_seguidos"] = max(0, FALLOS_PARA_PAUSAR - 1)
            return False

    def ttfb_estimado(self, proveedor: str) -> Optional[float]:
        with self._lock:
            e = self._prov.get(proveedor)
            return e["ewma_ttfb"] if e else None

    def resumen(self) -> dict:
        def pct(valores: List[float], p: float) -> Optional[float]:
            if not valores:
                return None
            v = sorted(valores)
            return round(v[min(len(v) - 1, int(p * len(v)))], 3)

        ahora = time.time()
        with self._lock:
            proveedores = {}
            for nombre, e in self._prov.items():
                rec = list(e["ttfb_recientes"])
                proveedores[nombre] = {
                    "llamadas": e["llamadas"], "ok": e["ok"], "fallos": e["fallos"],
                    "ttfb_promedio_s": round(e["ewma_ttfb"], 3) if e["ewma_ttfb"] is not None else None,
                    "ttfb_p50_s": pct(rec, 0.5), "ttfb_p95_s": pct(rec, 0.95),
                    "ultimo_total_s": e["ultimo_total"], "ultimo_modelo": e["ultimo_modelo"],
                    "ultimo_error": e["ultimo_error"], "en_pausa": ahora < e["pausado_hasta"],
                }
            etapas = {n: {"promedio_s": round(v["ewma"], 3), "ultimo_s": v["ultimo"], "n": v["n"]}
                      for n, v in self._etapas.items() if v["ewma"] is not None}
        return {"proveedores": proveedores, "etapas": etapas}


MEDIDOR = Medidor()


class Cronometro:
    """Mide UNA llamada a un proveedor. primer_token() marca cuándo llegó la primera
    letra; cerrar() guarda el resultado (solo la primera vez que se llama)."""

    def __init__(self, proveedor: str, modelo: str = "", ruta: str = "", medidor: Optional[Medidor] = None):
        self.proveedor, self.modelo, self.ruta = proveedor, modelo, ruta
        self.medidor = medidor or MEDIDOR
        self.t0 = time.perf_counter()
        self.ttfb: Optional[float] = None
        self._cerrado = False

    def primer_token(self) -> None:
        if self.ttfb is None:
            self.ttfb = time.perf_counter() - self.t0

    def cerrar(self, ok: bool, error=None, chars: int = 0) -> None:
        if self._cerrado:
            return
        self._cerrado = True
        total = time.perf_counter() - self.t0
        ttfb = self.ttfb if self.ttfb is not None else (total if ok else None)
        self.medidor.registrar(self.proveedor, self.modelo, self.ruta, ok, ttfb, total, error, chars)


def medir_stream(proveedor: str, modelo: str, ruta: str, generador, medidor: Optional[Medidor] = None):
    """Envuelve un generador de texto y mide tiempo al primer pedazo y tiempo total.
    Si el navegador cierra la conexión a medias NO se cuenta como fallo del proveedor."""
    cron = Cronometro(proveedor, modelo, ruta, medidor)
    chars = 0
    try:
        for pedazo in generador:
            cron.primer_token()
            chars += len(pedazo)
            yield pedazo
        cron.cerrar(chars > 0, None if chars > 0 else RuntimeError("respuesta vacía"), chars)
    except GeneratorExit:
        cron.cerrar(True, None, chars)
        raise
    except Exception as e:  # noqa: BLE001
        cron.cerrar(False, e, chars)
        raise


# ---------------------------------------------------------------------------
# 2) Clasificación de la consulta y orden de proveedores
# ---------------------------------------------------------------------------
def _normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFD", (texto or "").lower())
    return "".join(c for c in texto if unicodedata.category(c) != "Mn")


# Temas donde conviene el modelo más capaz y donde INSTRUCCION_SISTEMA completa importa
# (código, páginas web, organizadores gráficos, diagramas, matemáticas/física).
_RE_COMPLEJA = re.compile(
    r"\b(codigo|programa\w*|algoritmo\w*|funcion\w*|clase\w*|bucle\w*|variable\w*|array\w*|arreglo\w*|"
    r"recursi\w*|python|java|javascript|typescript|html|css|sql|php|react|node|flutter|kotlin|swift|"
    r"bug\w*|error\w*|excepcion\w*|depur\w*|compil\w*|ejecut\w*|script\w*|api|json|base de datos|"
    r"diagrama\w*|mermaid|organizador\w*|organigrama\w*|mapa mental|mapa conceptual|mapa de conceptos|cuadro sinoptico|esquema|causa.?efecto|"
    r"linea de tiempo|venn|espina de pescado|cuerpo libre|dcl|"
    r"pagina web|sitio web|aplicacion|"
    r"ensayo|demuestra|demostrac\w*|deriva\w*|integral\w*|ecuacion\w*|resuelve|resolver|problema|"
    r"ejercicio\w*|formula\w*|paso a paso|en detalle|detallad\w*)\b"
)
_SUBCADENAS_COMPLEJAS = ("c++", "c#", "```", "def ", "function ", "<div", "</", "();", "=>")


def clasificar_consulta(mensaje: str, hay_imagen: bool = False, hay_documento: bool = False,
                        contexto_codigo: bool = False, contexto_documento: bool = False,
                        max_chars_simple: Optional[int] = None) -> str:
    """'multimodal' | 'compleja' | 'simple'.

    Ante la duda se elige 'compleja' (más lenta pero más capaz): equivocarse hacia
    'simple' cuesta calidad; equivocarse hacia 'compleja' solo cuesta unos segundos."""
    if hay_imagen or hay_documento:
        return "multimodal"
    if contexto_documento or contexto_codigo:
        return "compleja"  # seguimiento de un documento o de código ya en la conversación
    limite = SIMPLE_MAX_CHARS if max_chars_simple is None else max_chars_simple
    texto = (mensaje or "").strip()
    if len(texto) > limite or texto.count("\n") >= 6:
        return "compleja"
    bajo = _normalizar(texto)
    if any(s in bajo for s in _SUBCADENAS_COMPLEJAS) or _RE_COMPLEJA.search(bajo):
        return "compleja"
    return "simple"


def orden_proveedores(ruta: str, disponibles: Dict[str, bool], medidor: Optional[Medidor] = None,
                      ruta_rapida: Optional[bool] = None) -> List[str]:
    """Orden en que se probarán los proveedores (de uno en uno, nunca en paralelo).

    Nombres: 'gemini', 'groq', 'compatibles' (DeepSeek/Mistral/OpenAI, si hay claves).
      - multimodal y compleja -> gemini, groq, compatibles (Gemini sigue siendo el primero
        para imágenes y documentos).
      - simple (con ruta rápida) -> groq, gemini, compatibles; si ya hay datos medidos de
        ambos y Gemini responde claramente más rápido, se invierte.
    Un proveedor pausado por fallos de servicio pasa al final."""
    medidor = medidor or MEDIDOR
    rapida = RUTA_RAPIDA if ruta_rapida is None else ruta_rapida
    if ruta == "simple" and rapida:
        base = ["groq", "gemini"]
        g, q = medidor.ttfb_estimado("gemini"), medidor.ttfb_estimado("groq")
        if g is not None and q is not None and g < 0.7 * q:
            base = ["gemini", "groq"]
        base.append("compatibles")
    else:
        base = ["gemini", "groq", "compatibles"]
    base = [p for p in base if disponibles.get(p)]
    activos = [p for p in base if not medidor.en_pausa(p)]
    pausados = [p for p in base if medidor.en_pausa(p)]
    return activos + pausados


# ---------------------------------------------------------------------------
# 3) Historial compacto
# ---------------------------------------------------------------------------
def _recortar_medio(texto: str, limite: int) -> str:
    if len(texto) <= limite:
        return texto
    cabeza = int(limite * 0.6)
    cola = max(0, limite - cabeza)
    return texto[:cabeza].rstrip() + "\n[…recortado…]\n" + (texto[-cola:].lstrip() if cola else "")


def compactar_historial(items: Sequence[Tuple[str, str, str]], max_mensajes: int = 12,
                        presupuesto_chars: int = 16000, recientes_completos: int = 2,
                        max_chars_reciente: int = 6000, max_chars_antiguo: int = 1200) -> List[Tuple[str, str]]:
    """items: lista cronológica de (rol, texto, extra).

    - Solo entran los últimos `max_mensajes` mensajes.
    - Los 2 más recientes pueden llegar a `max_chars_reciente`; los demás se recortan a
      `max_chars_antiguo` (se conserva el inicio y el final) y todo el historial respeta un
      presupuesto total: lo más antiguo se descarta primero.
    - `extra` (p. ej. el texto de un documento) NO se recorta y ancla al mensaje: se
      conserva aunque quede fuera de la ventana de mensajes.
    - Devuelve [(rol, texto_final)] en orden cronológico, empezando siempre por un mensaje
      de usuario."""
    n = len(items)
    if n == 0:
        return []
    inicio = max(0, n - max(1, max_mensajes))
    indices = [i for i in range(0, inicio) if items[i][2]] + list(range(inicio, n))
    restante = max(0, presupuesto_chars)
    elegidos = []
    for pos, i in enumerate(reversed(indices)):
        rol, texto, extra = items[i]
        reciente = pos < recientes_completos
        base = _recortar_medio(texto or "", max_chars_reciente if reciente else max_chars_antiguo)
        if not reciente and not extra:
            if restante <= 0:
                continue
            if len(base) > restante:
                base = _recortar_medio(base, max(200, restante))
        restante -= len(base)
        elegidos.append((i, rol, base + (("\n\n" + extra) if extra else "")))
    elegidos.sort(key=lambda x: x[0])
    resultado = [(rol, texto) for _, rol, texto in elegidos]
    while len(resultado) > 1 and resultado[0][0] != "user":
        resultado.pop(0)
    return resultado
