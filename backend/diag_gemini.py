"""Diagnóstico de Gemini (una llamada mínima por variante; no imprime tus claves).
Uso, desde backend con el venv activo:  python diag_gemini.py"""
from dotenv import load_dotenv

load_dotenv()
from claves import leer_claves  # noqa: E402
from google import genai  # noqa: E402
from google.genai import types  # noqa: E402

claves = leer_claves("GEMINI")
if not claves:
    raise SystemExit("No hay GEMINI_API_KEY(S) en .env")
k = claves[0]


def probar(nombre, cliente, modelo="gemini-flash-latest"):
    try:
        r = cliente.models.generate_content(model=modelo, contents="Responde solo: ok")
        print(f"{nombre:<28} OK    -> {(r.text or '').strip()[:20]}")
    except Exception as e:  # noqa: BLE001
        print(f"{nombre:<28} ERROR -> {str(e)[:140]}")


probar("sin http_options", genai.Client(api_key=k))
probar("con timeout (mi cambio)", genai.Client(api_key=k, http_options=types.HttpOptions(timeout=25000)))
probar("v1beta + timeout", genai.Client(api_key=k, http_options=types.HttpOptions(api_version="v1beta", timeout=25000)))
print("\nModelos 'flash' que tu clave puede usar:")
try:
    for m in genai.Client(api_key=k).models.list():
        if "flash" in m.name:
            print("  ", m.name)
except Exception as e:  # noqa: BLE001
    print("  no se pudo listar:", str(e)[:140])
