# CodIA - App Multiplataforma

Convierte el prototipo de chatbox en una app real que funciona igual en
Android, iOS, Windows, Mac y Linux, usando **un solo backend** y un
**frontend web instalable (PWA)**.

## ¿Por qué este stack?

- **Backend: FastAPI (Python)** — reutiliza exactamente la misma lógica de
  IA que ya tenías en `chatbox_streamlit.py` (Gemini primero, Groq de
  respaldo), pero expuesta como una API REST simple (`/api/chat`). Así
  cualquier pantalla puede hablarle al mismo "cerebro".
- **Frontend: PWA (HTML/CSS/JS, tu mismo diseño)** — una Progressive Web
  App es la forma más simple de lograr *multiplataforma de verdad* sin
  aprender Flutter/React Native ni pagar cuentas de desarrollador: el
  usuario abre un link y elige "Instalar app" (o "Agregar a pantalla de
  inicio" en iOS), y queda con un ícono, pantalla completa y la app
  funcionando como una app nativa, en cualquier dispositivo con navegador.

## Estructura

```
codia-app/
├── backend/
│   ├── app.py            # API FastAPI (Gemini + Groq)
│   ├── requirements.txt
│   └── .env.example      # copia esto a .env con tus claves
├── frontend/
│   ├── index.html         # la app (mismo diseño de tu chatbox.html)
│   ├── manifest.json       # hace la app instalable como PWA
│   ├── sw.js                # service worker (shell offline)
│   └── icon.svg
└── mobile/                 # envoltorio Capacitor -> apps nativas Android/iOS
    ├── package.json
    ├── capacitor.config.json
    └── www/                 # copia del frontend usada para compilar el .apk/.ipa
```

## Novedades v4: generar imágenes, leer documentos y voz

- **Generar imágenes:** el botón 🎨 activa el "modo generar imagen" — escribes
  una descripción y CodIA la crea con Gemini (modelo configurable en
  `GEMINI_IMAGE_MODEL` dentro de `.env`, por si Google cambia el nombre del
  modelo con el tiempo). Solo funciona con Gemini; Groq no genera imágenes.
- **Leer documentos:** el botón 📄 deja adjuntar un PDF o un Word (.docx).
  El backend extrae el texto (con `pypdf` y `python-docx`) y se lo pasa a
  la IA como contexto antes de tu pregunta — útil para pedirle que resuma
  un enunciado de tarea o revise un documento de código pegado en Word.
  Los documentos muy largos se recortan a ~6000 caracteres para no gastar
  de más en tokens.
- **Voz:**
  - *Hablar en vez de escribir:* el botón 🎤 graba tu voz con `MediaRecorder`
    (una API estándar de grabación, soportada en todos los navegadores
    modernos — a diferencia de `SpeechRecognition`, que Brave y Firefox
    bloquean porque depende de un servicio de Google) y manda el audio al
    backend, que lo transcribe con **Whisper a través de Groq**
    (`whisper-large-v3-turbo`, en español). El botón se oculta solo si el
    backend no tiene Groq configurado, o si el navegador no soporta
    grabación. Requiere `https://` o `localhost` — los navegadores no dan
    acceso al micrófono en HTTP plano.
  - *Escuchar las respuestas:* el interruptor "🔊 Voz" en el encabezado
    hace que CodIA lea sus respuestas en voz alta (con `SpeechSynthesis`,
    del navegador — sin costo ni API externa). También hay un botón 🔊 en
    cada burbuja para releer un mensaje puntual.
  - *Para cuando compiles la app nativa (Android/iOS):* `getUserMedia`
    (usado por `MediaRecorder`) sí funciona dentro del WebView de
    Capacitor, pero necesita permisos nativos declarados. En Android,
    agrega `<uses-permission android:name="android.permission.RECORD_AUDIO"/>`
    a `mobile/android/app/src/main/AndroidManifest.xml` después de correr
    `npx cap add android`. En iOS, agrega la clave `NSMicrophoneUsageDescription`
    (con un texto explicando para qué se usa) a `mobile/ios/App/App/Info.plist`
    después de `npx cap add ios`. Sin esto, el permiso se deniega en
    silencio y el botón no hará nada dentro de la app compilada.

## Novedades v3: auto-depuración y diagramas de flujo

- **Auto-depuración con un clic:** si al presionar "▶ Ejecutar" el código
  falla, aparece un botón "🩹 Corregir con IA" justo debajo del error. Al
  presionarlo, se le manda automáticamente a CodIA el código + el error
  real de la ejecución, pidiéndole que lo corrija y explique en 1-2 frases
  qué estaba mal — cierra el ciclo escribir → ejecutar → fallar → corregir
  sin que el estudiante tenga que copiar/pegar nada manualmente.
- **Diagramas de flujo automáticos:** la IA ahora puede generar bloques
  ```mermaid``` cuando explicar un algoritmo con un diagrama ayuda más que
  puro texto (por ejemplo, para un `if/else` anidado o un bucle). El
  frontend los detecta igual que a los bloques de código, pero en vez de
  mostrar un botón "Ejecutar" los dibuja como un diagrama real usando
  [Mermaid.js](https://mermaid.js.org/) (cargado desde CDN).

## Novedades v2: base de datos, imágenes y ejecución de código

- **Base de datos:** el backend ahora usa SQLite (vía SQLAlchemy) en
  `backend/codia.db`, creado automáticamente la primera vez que corres el
  servidor. Cada dispositivo genera un identificador anónimo (guardado en
  `localStorage`) y sus conversaciones/mensajes se guardan de verdad en la
  base de datos — ya no dependen solo del navegador. La barra lateral
  (como la que tenías en la versión Streamlit) lista esas conversaciones,
  permite crear "Nuevo chat" y borrarlas.
  ⚠️ Si despliegas en un host con disco *no persistente* (algunos planes
  gratuitos de Render, por ejemplo), el archivo `.db` se puede borrar en
  cada redeploy — para producción real conviene migrar a Postgres
  (cambiar solo `DATABASE_URL` en `app.py`, el resto del código no cambia).
- **Imágenes:** el botón 📎 deja adjuntar una foto (por ejemplo, un
  pantallazo de un error o de código) que Gemini analiza directamente
  (es multimodal). Las imágenes se guardan en `backend/uploads/` y se
  sirven en `/api/imagenes/<archivo>`. El respaldo Groq/Llama es solo de
  texto, así que si Gemini falla y cae a Groq, avisa que no pudo ver la
  imagen.
- **Ejecutar código (la parte "innovadora" para una IA de código):** cuando
  CodIA sugiere un bloque de código, el frontend lo detecta automáticamente
  y agrega botones "📋 Copiar" y "▶ Ejecutar". Ejecutar corre el código de
  verdad usando [Piston](https://github.com/engineer-man/piston), una API
  pública y gratuita de sandboxing (sin necesidad de clave), y muestra la
  salida (o el error) justo debajo del bloque — el estudiante puede probar
  lo que la IA propone sin salir de la app ni instalar nada.

## Cómo ejecutarlo localmente

### 1. Backend

```bash
cd backend
python -m venv venv
source venv/bin/activate        # en Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env            # y pega tus claves de Gemini/Groq dentro
uvicorn app:app --reload --host 0.0.0.0 --port 8000
```

Verifica que funciona abriendo `http://127.0.0.1:8000/docs` (documentación
automática de la API).

### 2. Frontend

No necesita build ni instalación: es HTML/CSS/JS puro. Solo sírvelo con
cualquier servidor estático (abrir el archivo directamente con `file://`
no permite el service worker, así que usa un servidor simple):

```bash
cd frontend
python -m http.server 5500
```

Abre `http://localhost:5500` en el navegador. Deberías ver el chat
funcionando y conectado al backend (el indicador bajo el encabezado dice
"● Conectado a CodIA").

## Cómo instalarla como app

Con el frontend servido desde una URL con **HTTPS** (requisito de las PWA
fuera de `localhost`):

- **Android (Chrome):** menú ⋮ → "Instalar app" o "Agregar a pantalla de inicio".
- **iPhone (Safari):** botón compartir → "Agregar a pantalla de inicio".
- **Windows/Mac/Linux (Chrome/Edge):** ícono de instalar (⊕) en la barra de direcciones.

## Arquitectura de CodIA: modo local y modo público

CodIA conserva **un solo frontend y un solo backend**. La interfaz selecciona
el backend automáticamente según dónde se abra:

- **Local:** si abres `http://localhost:5500`, conecta con
  `http://127.0.0.1:8000` y guarda los datos en `backend/codia.db` (SQLite).
- **Público:** si abres la web publicada, conecta con el backend HTTPS definido
  como valor público en `frontend/index.html`. La base de datos recomendada es
  PostgreSQL en Neon, usando `DATABASE_URL` como variable privada del backend.
- **Prueba desde la web pública contra tu PC:** puedes abrir la web con
  `?api=https://TU-TUNEL.trycloudflare.com`. La dirección se guarda en ese
  navegador. `?api=reset` borra la selección manual y vuelve al backend automático.
- También puedes fijar una URL antes del script mediante `window.CODIA_API_URL`.

### 1. Ejecutar CodIA localmente

En una terminal:

```bash
cd backend
python -m venv venv
# Windows:
venv\Scripts\activate
# macOS/Linux:
# source venv/bin/activate
pip install -r requirements.txt
# Copia .env.example a .env y configura tus claves privadas
uvicorn app:app --reload --host 127.0.0.1 --port 8000
```

En otra terminal:

```bash
cd frontend
python -m http.server 5500
```

Abre `http://localhost:5500`. En este modo CodIA usa SQLite local y no necesita
una base de datos de Internet. Si el archivo `backend/.env` contiene un
`DATABASE_URL` antiguo, elimínalo para que se use SQLite.

### 2. Publicar el backend

1. Sube el repositorio a GitHub **sin incluir `.env`, `codia.db`, `uploads/`,
   `venv/` ni claves API**.
2. En Render, crea un Web Service usando el Blueprint `render.yaml` o configura:
   - Root Directory: `backend`
   - Build Command: `pip install -r requirements.txt`
   - Start Command: `uvicorn app:app --host 0.0.0.0 --port $PORT`
3. Configura las variables privadas `GEMINI_API_KEYS`, `GROQ_API_KEYS` y
   `DATABASE_URL`. La última debe ser la URL PostgreSQL de Neon. Configura también
   `JUDGE0_URL` si usarás un ejecutor distinto del predeterminado.
4. En `frontend/index.html`, confirma que `API_PUBLICA` apunte a la URL HTTPS
   real del backend que Render asignó. Después vuelve a publicar el frontend.

### 3. Crear la base de datos pública en Neon

1. Crea un proyecto PostgreSQL en Neon.
2. Copia la cadena de conexión (incluye usuario, contraseña, host y nombre de BD).
3. En Render, pega esa cadena como variable `DATABASE_URL`.
4. No pegues la cadena en el frontend, en GitHub ni en este README.

El backend ya normaliza URLs `postgres://` y usa SQLAlchemy para SQLite y
PostgreSQL. En local, si `DATABASE_URL` no existe, usa `backend/codia.db`.

### 4. Ejecución de código dentro de CodIA

- JavaScript que usa APIs del navegador se ejecuta en un Web Worker del frontend.
- Python puede ejecutarse en el navegador mediante Pyodide.
- JavaScript que necesita Node.js y lenguajes como C, C++, Java, C#, PHP, Ruby,
  Go y TypeScript usan el endpoint `/api/ejecutar-codigo` del backend y el motor
  Judge0 configurado.
- Si el backend no responde, JavaScript y Python pueden recurrir al navegador;
  los demás lenguajes necesitan que el servicio de ejecución esté disponible.

Judge0 CE público es un servicio compartido y puede tener límites o periodos de
indisponibilidad. Para una demostración de grado más fiable, conviene desplegar
una instancia propia de Judge0 o contratar un servicio con cuota garantizada.
No ejecutes código de usuarios directamente en el proceso de FastAPI.

### 5. Prueba pública desde tu computadora

Para que la web pública pueda llegar a tu backend local, expón el puerto 8000
mediante un túnel HTTPS (por ejemplo, Cloudflare Tunnel) y abre la web con:

```text
https://TU-WEB-PUBLICA/?api=https://TU-TUNEL.trycloudflare.com
```

Esto sirve para pruebas, no como alojamiento permanente: tu PC y el túnel deben
permanecer encendidos.

---

## Publicarla en Google Play Store y Apple App Store

Para que aparezca como una app real e instalable desde las tiendas, se
envuelve el mismo frontend con **Capacitor** (carpeta `mobile/`), que
genera un proyecto Android nativo y un proyecto Xcode nativo a partir de
tu misma app web.

⚠️ **Requisito importante:** compilar el `.apk` necesita Android Studio, y
compilar el `.ipa` necesita una **Mac con Xcode** (Apple no permite
compilar para iOS desde Windows/Linux). Estos pasos debes correrlos en tu
propia computadora — no se pueden ejecutar en este chat.

### 1. Antes de compilar

1. Despliega el `backend/` en un servicio con HTTPS (Render, Railway,
   Fly.io) — ver sección anterior.
2. `mobile/www/` se mantiene sincronizado con `frontend/`; si cambias el
   backend, configura `window.CODIA_API_URL` en el frontend antes de compilar.
3. Ten a mano un ícono cuadrado de tu app en **1024×1024px PNG** (puedes
   partir del `icon.svg` incluido, exportado a PNG con cualquier editor).

### 2. Generar los proyectos nativos

```bash
cd mobile
npm install
npx cap init            # si pregunta, usa los valores de capacitor.config.json
npx cap add android
npx cap add ios         # solo funciona en macOS
npx capacitor-assets generate --iconBackgroundColor '#2575fc' --icon tu-icono-1024.png
npx cap sync
```

Esto crea las carpetas `mobile/android/` y `mobile/ios/` con proyectos
Android Studio / Xcode completos y listos para abrir.

### 3. Compilar y probar

- **Android:** `npx cap open android` → se abre Android Studio → botón
  ▶ para probar en un emulador o celular conectado por USB. Cuando estés
  listo para publicar: `Build → Generate Signed Bundle/APK` (crea primero
  un *keystore*, guárdalo con mucho cuidado, lo necesitas para cada
  actualización futura).
- **iOS:** `npx cap open ios` → se abre Xcode → necesitas una cuenta de
  Apple Developer para firmar el build, incluso para probarlo en un
  iPhone físico.

### 4. Publicar

| | Google Play | Apple App Store |
|---|---|---|
| Costo | $25 USD pago único | $99 USD/año |
| Cuenta | [play.google.com/console](https://play.google.com/console) | [developer.apple.com](https://developer.apple.com) |
| Formato | `.aab` (Android App Bundle) | subir con Xcode/Transporter a App Store Connect |
| Revisión | Horas a ~2 días | Días (puede pedir cambios) |
| Obligatorio | Política de privacidad (URL pública), cuestionario de clasificación de contenido | "App Privacy" (qué datos recopila), a veces piden una cuenta de prueba |

Como CodIA envía los mensajes del usuario a Gemini/Groq, ambas tiendas
te van a pedir una **política de privacidad** explicando eso — puede ser
una página sencilla (una más para desplegar junto al frontend).

## Novedades v5: respuestas en streaming

- El chat ahora usa `/api/chat/stream` en vez de esperar la respuesta
  completa: el texto de CodIA va apareciendo palabra por palabra a medida
  que la IA lo genera, como en ChatGPT, en vez de aparecer todo de golpe
  al final. Mientras llega, se muestra como texto plano; en cuanto termina,
  se reemplaza por la versión con formato completo (bloques de código con
  sus botones, diagramas Mermaid, etc.), porque esas cosas necesitan el
  texto completo para reconocer dónde empiezan y terminan.
- Si Gemini fallara a mitad de una respuesta ya empezada a mostrar, no hay
  forma de "deshacerla" y cambiar a Groq sin que se vea raro — en ese caso
  el chat simplemente avisa que la conexión se interrumpió, en vez de
  perder silenciosamente lo que ya se había mostrado.
- El endpoint anterior sin streaming (`/api/chat`) se mantiene tal cual,
  por si en el futuro construyes otro cliente (por ejemplo, un plugin de
  terceros) que prefiera recibir la respuesta completa de una sola vez.

## Novedades v6: imágenes, documentos y ejecución de código arreglados

Qué fallaba y cómo quedó (no se quitó ninguna función):

- **Ejecutar código.** La API pública de Piston (`emkc.org`) **dejó de ser gratuita el
  15-feb-2026** (ahora exige autorización), por eso "▶ Ejecutar" daba error. Ahora:
  1. **JavaScript** corre directo en el navegador (Web Worker aislado, sin red, con
     límite de 8 s). Si el código usa `require`/`process` (Node), va al servidor.
  2. **Los demás lenguajes** (y Python) se ejecutan en **Judge0 CE** (`ce.judge0.com`,
     gratuito y de código abierto) desde el backend. Soporta datos de entrada (`stdin`).
  3. **Si el servidor no responde**, JavaScript y **Python** se ejecutan igual en el
     navegador (Python con Pyodide, ~10 MB la primera vez; luego queda en caché).
  - Si un programa pide datos (`input()`, `Scanner`, `scanf`, `prompt`…), aparece una
    cajita **"Entrada del programa"** bajo el código: una línea por cada dato.
  - Debajo de cada resultado se indica dónde se ejecutó (navegador / servidor).
  - Judge0 público es compartido y tiene límites; para algo más estable instala el tuyo
    y pon su dirección en `JUDGE0_URL` (ver `.env.example`). Piston sigue disponible como
    motor opcional si tienes `PISTON_API_KEY` o tu propio servidor (`PISTON_URL`).
- **Analizar imágenes.** Gemini recibía la imagen como texto base64 dentro de un
  diccionario (el SDK la volvía a codificar y llegaba dañada). Ahora se envía como bytes
  con `types.Part.from_bytes` y con el MIME real. Además:
  - Si Gemini falla, el respaldo **Groq ahora también ve imágenes**
    (`GROQ_VISION_MODELS`; se prueban en orden porque Groq retira modelos seguido:
    `llama-4-scout` se retiró en julio de 2026).
  - El navegador reduce las fotos grandes (máx. 1800 px) antes de subirlas.
  - Si nada puede ver la imagen, CodIA lo dice en vez de responder sin verla.
- **Analizar documentos.**
  - Gemini recibe el **PDF completo** (tablas, gráficos y hasta PDFs escaneados); el texto
    extraído queda como respaldo para Groq.
  - El texto de Word ahora incluye las **tablas**, en orden.
  - El texto del documento **se guarda en la conversación**: las preguntas siguientes
    también pueden usarlo (antes solo lo veía la IA en el mensaje en que se subió).
  - Límite de lectura subido a 12 000 caracteres (`DOC_MAX_CHARS`; a Groq se le mandan 6 000).
  - Los errores ya no se disfrazan de "documento no válido"; se avisa si pesa más de 12 MB.
- **Base de datos:** al arrancar se agregan solas las columnas que falten en `mensajes`
  (`imagen_url`, `documento_url`, `documento_nombre`, `contexto_documento`). Antes, una
  base creada con una versión vieja daba error 500 al guardar mensajes con adjuntos.
- Pruebas nuevas: `backend/tests/test_adjuntos_y_codigo.py`.

## Qué extendería primero

1. **Confirmar los permisos nativos de micrófono** una vez compiles para
   Android/iOS (ver la sección de Voz más arriba) — el mecanismo en sí
   (grabar + transcribir con Whisper) ya funciona en cualquier navegador,
   solo falta declarar el permiso nativo en cada plataforma.
2. **Autenticación real de usuarios** — ahora mismo el "usuario" es solo un
   UUID anónimo generado en el dispositivo; si alguien borra el
   `localStorage` o cambia de celular, pierde el acceso a su historial
   (aunque los datos siguen en la base de datos). Agregar login (aunque
   sea simple, con Firebase Auth) permitiría recuperar el historial desde
   cualquier dispositivo.
3. **Rate limiting / control de costos** en el backend, para que la API de
   Gemini/Groq (generación de imágenes incluida) no se pueda saturar si el
   proyecto se comparte públicamente (por ejemplo con `slowapi`).

---

## Varias claves de API (evitar saturación)

Los planes gratuitos de Gemini y Groq limitan las peticiones **por clave**. CodIA acepta
varias claves por proveedor (`backend/claves.py`):

```env
GEMINI_API_KEYS=clave1,clave2,clave3
GROQ_API_KEYS=claveA,claveB
```

- **Reparto:** cada petición empieza por la siguiente clave (round-robin).
- **Failover:** si una clave responde 429 / cuota agotada, entra en pausa unos minutos y la
  misma petición se reintenta con otra, sin que el usuario lo note (en streaming, solo si el
  error ocurre antes de la primera letra).
- **Claves inválidas** se apartan 6 horas. Si todas las de Gemini fallan, se usa Groq.
- Funcionan también `GEMINI_API_KEY`, `GEMINI_API_KEY_2` … `_20` (igual para `GROQ_`).
- Para que sirva de verdad, crea las claves en **cuentas/proyectos de Google distintos**:
  varias claves del mismo proyecto comparten la misma cuota.
- `GET /api/estado` muestra cuántas claves hay y cuántas están en pausa.
- Pruebas: `cd backend && python -m unittest discover tests -v`
