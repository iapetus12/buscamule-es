# BuscaMule ES

Aplicación de escritorio (Linux AppImage / Web) para **centralizar búsquedas eD2K/Kad** y **controlar remotamente aMule WebUI** en una Raspberry Pi / Docker, con reescaneo automático en **Jellyfin** al finalizar las descargas.

## Arquitectura

```mermaid
flowchart LR
  UI["App de Escritorio<br/>Electron + WebView + SPA"] -->|"IPC ed2k:// + HTTP local<br/>Cabecera CSRF X-BM"| PY["Backend Python 3<br/>server.py + amule.py"]
  PY -->|"Sesión CookieJar<br/>POST /footer.php y dload/search"| AM["aMule WebUI (Docker)<br/>Raspberry Pi :4711"]
  PY -->|"Watcher en segundo plano<br/>POST /Library/Refresh"| JF["Jellyfin<br/>Raspberry Pi :8096"]
```

## Características técnicas

- **Backend Python puro (cero dependencias):** servidor `ThreadingHTTPServer` que gestiona sesiones con `http.cookiejar`, descompresión `gzip` y parseo de respuestas HTML de `aMuleWeb`.
- **Integración completa con aMuleWeb (`POST`):**
  - Autenticación automática y gestión de sesiones expiradas.
  - Envío individual o en lote de enlaces `ed2k://` con selección de categoría.
  - Búsqueda directa en la red **Global / Kad / Servidor local** de aMule con filtros por idioma y calidad.
  - Monitorización en tiempo real de descargas (progreso, velocidad, estado, pausar/reanudar/cancelar).
- **Navegador integrado con captura IPC (`Electron`):**
  - `<webview>` aislado con sesión persistente para portales `ed2k://`.
  - `preload.js` con `contextIsolation: true` que intercepta clics en enlaces `ed2k://` y los redirige automáticamente a la Raspberry Pi sin abrir clientes locales.
  - Extracción masiva de enlaces `ed2k://` de la página actual con un solo clic.
- **Vigilante para Jellyfin:** hilo en segundo plano que detecta cuándo una descarga activa desaparece o alcanza el 100 % y solicita a Jellyfin la actualización de la biblioteca.
- **Seguridad:** escucha únicamente en `127.0.0.1`, protección CSRF (`X-BM`) y credenciales guardadas en `~/.config/buscamule-es/config.json` con permisos `0600`.

## Uso rápido

### Modo web (solo Python 3)
```bash
python3 server.py        # http://localhost:8766
python3 server.py 9000   # puerto personalizado
```

### Modo escritorio (Electron / AppImage)
```bash
cd desktop
npm install
npm start       # ejecutar en desarrollo
npm run dist    # generar AppImage en desktop/dist/
```

En **⚙ Ajustes** introduce la dirección de tu aMuleWeb (por ejemplo `http://raspberrypi.local:4711`), su contraseña (`WEBUI_PWD` en Docker) y opcionalmente la clave API de Jellyfin.

## Estructura del proyecto

```
├── server.py          # Servidor HTTP y API REST local
├── amule.py           # Cliente HTTP/HTML para aMuleWeb, Jellyfin API y vigilante
├── index.html         # Interfaz con pestañas, drawer de descargas y filtros
└── desktop/
    ├── main.js        # Proceso principal Electron e interceptación ed2k://
    ├── preload.js     # Puente IPC seguro (contextBridge)
    ├── package.json   # Configuración de electron-builder (AppImage)
    └── icon.svg/png   # Icono de la aplicación
```

## Aviso legal

Proyecto desarrollado con fines educativos y de administración remota de servidores domésticos (*homelab*). Úsalo únicamente para contenido libre, de dominio público o del que poseas derechos.
