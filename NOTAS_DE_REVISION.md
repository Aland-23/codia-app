# Notas de revisión de CodIA

## Cambios aplicados

- Se corrigió la selección de la URL del backend en `frontend/index.html`.
  - Por defecto usa `https://codia-backend.onrender.com`.
  - Permite seleccionar un túnel Cloudflare o ngrok mediante `?api=https://...`.
  - La URL se guarda en el navegador y `?api=reset` elimina esa selección.
  - Se valida el dominio para no aceptar cualquier URL arbitraria desde el parámetro.
- Se sincronizó `mobile/www/index.html` con `frontend/index.html` para que Capacitor incluya las mismas funciones web.
- Se actualizó el nombre de caché del Service Worker a `codia-shell-v5` para forzar la renovación de archivos antiguos.
- Se retiró el modelo Llama 4 Scout de la lista de respaldo de visión de Groq. Se dejaron Qwen 3.8 y Qwen 3.6, que aparecen en la documentación vigente de Groq.
- Se actualizó el README con el flujo para conectar la web publicada a un backend local mediante un túnel HTTPS.

## Verificaciones realizadas

- `python -m py_compile` sobre el backend y las pruebas: correcto.
- 49 pruebas unitarias/de integración: correctas usando un SDK de Gemini simulado para no hacer llamadas reales ni necesitar claves.
- Sintaxis JavaScript del frontend web y móvil: correcta.
- Pruebas del selector `API_URL`: backend predeterminado, guardar túnel, restablecer y rechazar URL no permitida: correctas.
- `frontend/index.html` y `mobile/www/index.html` quedaron sincronizados.

## Antes de publicar

- Instala las dependencias del backend con `pip install -r backend/requirements.txt` (o desde `backend/`, `pip install -r requirements.txt`).
- Configura las claves reales en `backend/.env` o en las variables del hosting. No pongas claves en el frontend ni en `.env.example`.
- Las pruebas no sustituyen una prueba en vivo con tus claves de Gemini/Groq y con el servicio Judge0; esa validación requiere conexión y credenciales reales.

## Arquitectura local + pública (opción C)

- El frontend detecta automáticamente `localhost` / `127.0.0.1` y conecta con
  `http://127.0.0.1:8000`; en un dominio público usa la URL pública de Render.
- Se mantiene `window.CODIA_API_URL` como configuración fija y `?api=` para
  pruebas con túneles HTTPS. `?api=reset` limpia la selección manual.
- Se sincronizó `mobile/www/index.html` con `frontend/index.html` y se elevó
  el caché del Service Worker a `codia-shell-v6`.
- El Blueprint de Render ya no crea una base PostgreSQL gratuita que caduca.
  Ahora solicita `DATABASE_URL` como variable privada para conectar Neon.
- `CODE_RUNNERS` queda en `judge0` por defecto; Piston solo se habilita si se
  configura un endpoint propio o una autorización válida.
- README actualizado con pasos de modo local (SQLite), público (Render + Neon)
  y conexión temporal de la web pública a un backend local.

## Validación de esta revisión

- `py_compile` de backend y pruebas: correcto.
- 16 pruebas específicas de ejecución Judge0 y gestión de claves: correctas.
- Sintaxis JavaScript de los scripts inline de web y móvil: correcta.
- Selector de API probado con `localhost`, `127.0.0.1` y dominio público: correcto.
- Copias `frontend/index.html` y `mobile/www/index.html`: idénticas.
- La suite completa de 49 pruebas se intentó ejecutar, pero en este entorno
  no está instalado `google-genai`; por eso fallan pruebas que esperan el SDK
  simulado de Gemini y varias pruebas de integración caen a Groq. Esto no es
  una validación end-to-end ni sustituye una prueba con claves reales.
- No se verificó en vivo Render, Neon, Gemini, Groq ni Judge0; requieren
  configuración y conectividad desde tu computadora/cuentas.

## Corrección del chatbox: vista previa HTML integrada (07-12-2026)

- Se añadió `html`, `htm` y `html5` a los lenguajes que muestran el botón de ejecución en los bloques de código del chat.
- Los bloques HTML se muestran en un `iframe` con `sandbox="allow-scripts"`, sin `allow-same-origin`, y una política CSP restrictiva que bloquea conexiones de red, formularios, objetos y marcos externos. Esto permite previsualizar páginas autocontenidas sin darles acceso al origen de CodIA.
- La vista previa se genera dentro del mismo bloque de código del chatbox; no requiere backend ni Judge0.
- Se reforzó `INSTRUCCION_SISTEMA` para que, cuando el usuario pida crear/probar/ejecutar una página web, CodIA responda con un único bloque `html` autocontenido (HTML + CSS en `<style>` + JS en `<script>`) y no recomiende copiarlo a editores externos.
- Se sincronizó `frontend/index.html` con `mobile/www/index.html`.

### Verificaciones y límites

- `backend/app.py`: compilación Python correcta.
- JavaScript inline del frontend: `node --check` correcto.
- Las pruebas de backend no completaron todas: parte de las pruebas requiere `google-genai`, que no está instalado en este entorno; una prueba de integración también cae en el proveedor alternativo simulado por esa ausencia. No se afirma validación end-to-end con proveedores reales.
- La vista previa HTML requiere probarse en el navegador real de CodIA después de instalar/actualizar estos archivos.


## Corrección adicional: botón HTML independiente del backend (08-12-2026)

- Se corrigió la condición que habilita el botón Ejecutar: los bloques HTML ahora pueden ejecutarse aunque la API indique que el motor remoto no está disponible, porque la vista previa se renderiza localmente en un iframe y no utiliza Judge0.
- Los demás lenguajes continúan dependiendo de la capacidad de ejecución anunciada por el backend.
- Se sincronizó la versión móvil y se incrementó el caché del Service Worker a `codia-shell-v7` para evitar servir una interfaz antigua.

### Validación de esta corrección

- `node --check` de los scripts JavaScript inline: correcto.
- Prueba estática de la condición de habilitación HTML: correcta.
- Suite backend: 40 pasaron y 9 fallaron porque el entorno de prueba no tiene instalado `google-genai`; las fallas se concentran en pruebas que esperan el SDK de Gemini y su failover simulado. No se ha validado el chat real con claves ni la vista previa en un navegador.
