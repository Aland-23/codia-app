"""
Mide cuánto tarda CADA proveedor con la configuración real de CodIA (tu .env, la
instrucción del sistema completa, los timeouts nuevos).

Hace UNA llamada pequeña por proveedor, una tras otra (nunca en paralelo), así que el
costo es mínimo. Solo prueba los proveedores que tengan clave configurada.

Uso (desde la carpeta backend, con el entorno virtual activado):
    python medir_proveedores.py            # una llamada por proveedor
    python medir_proveedores.py --veces 3  # tres por proveedor (la 1.ª suele ser la más lenta)

Verás una línea [CodIA][tiempo] por llamada (ttfb = segundos hasta la primera letra,
total = segundos hasta terminar) y una tabla al final.
"""
import argparse
import time

import app as codia

PREGUNTA = "Responde solo con la palabra: ok"


def _pruebas():
    pruebas = []
    if codia.GEMINI_DISPONIBLE:
        pruebas.append(("gemini", None,
                        lambda: codia._stream_gemini("simple", PREGUNTA, [], None, None, None, None, None)))
    if codia.GROQ_DISPONIBLE:
        pruebas.append(("groq", None, lambda: codia._stream_groq("simple", PREGUNTA, [], None, None)))
    for proveedor in list(codia.PROVEEDORES_COMPATIBLES):
        pruebas.append((proveedor["nombre"], proveedor,
                        lambda: codia._stream_proveedores_compatibles(codia._mensajes_groq([], PREGUNTA), "simple")))
    return pruebas


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--veces", type=int, default=1, help="llamadas por proveedor (por defecto 1)")
    args = ap.parse_args()

    pruebas = _pruebas()
    if not pruebas:
        print("No hay ningún proveedor configurado en .env (GEMINI_API_KEYS / GROQ_API_KEYS / ...).")
        return

    filas = []
    todos = list(codia.PROVEEDORES_COMPATIBLES)
    for nombre, compat, fabrica in pruebas:
        for n in range(1, args.veces + 1):
            if compat is not None:
                codia.PROVEEDORES_COMPATIBLES = [compat]  # que mida SOLO este, sin saltar al siguiente
            t0 = time.perf_counter()
            texto, error = "", ""
            try:
                for pedazo, _ in fabrica():
                    texto += pedazo
            except Exception as e:  # noqa: BLE001
                error = str(e)[:90]
            finally:
                codia.PROVEEDORES_COMPATIBLES = todos
            filas.append((nombre, n, time.perf_counter() - t0, texto.strip()[:20], error))

    print("\n==== Resultado (segundos hasta terminar una respuesta de una palabra) ====")
    print(f"{'proveedor':<10} {'n':>2} {'seg':>7}  respuesta / error")
    for nombre, n, seg, texto, error in filas:
        print(f"{nombre:<10} {n:>2} {seg:7.2f}  {('ERROR: ' + error) if error else texto}")
    print("\nTiempo hasta la primera letra (promedio móvil) por proveedor:")
    for nombre, d in codia.MEDIDOR.resumen()["proveedores"].items():
        print(f"  {nombre:<10} ttfb={d['ttfb_promedio_s']}  ok={d['ok']} fallos={d['fallos']} ultimo_error={d['ultimo_error'] or '-'}")


if __name__ == "__main__":
    main()
