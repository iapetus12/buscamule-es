// BuscaMule ES — app de escritorio (Electron) para Hispashare + aMule en Raspberry Pi.
const { app, BrowserWindow, shell, Menu, dialog, clipboard } = require("electron");
const { spawn } = require("child_process");
const net = require("net");
const path = require("path");
const http = require("http");
const fs = require("fs");

let server = null;
let win = null;

function appDir() {
  const packed = path.join(process.resourcesPath || "", "app", "server.py");
  return fs.existsSync(packed) ? path.dirname(packed) : path.join(__dirname, "..");
}

function freePort() {
  return new Promise((resolve, reject) => {
    const s = net.createServer();
    s.listen(0, "127.0.0.1", () => {
      const { port } = s.address();
      s.close(() => resolve(port));
    });
    s.on("error", reject);
  });
}

function waitReady(port, tries = 60) {
  return new Promise((resolve, reject) => {
    const attempt = (n) => {
      http.get({ host: "127.0.0.1", port, path: "/" }, (res) => {
        res.resume();
        resolve();
      }).on("error", () => (n > 0 ? setTimeout(() => attempt(n - 1), 100) : reject(new Error("El servidor no arrancó"))));
    };
    attempt(tries);
  });
}

async function startServer() {
  const port = await freePort();
  const py = process.platform === "win32" ? "python" : "python3";
  server = spawn(py, [path.join(appDir(), "server.py"), String(port)], { stdio: ["ignore", "inherit", "inherit"] });
  server.on("error", (e) => {
    dialog.showErrorBox("BuscaMule ES", "No se pudo ejecutar Python 3.\n\n" + e.message);
    app.quit();
  });
  await waitReady(port);
  return port;
}

function forwardEd2k(url) {
  if (win && !win.isDestroyed()) {
    win.webContents.send("ed2k", url);
  }
}

function attachContextMenu(wc) {
  wc.on("context-menu", (_e, p) => {
    const items = [];
    if (p.linkURL && /^ed2k:\/\//i.test(p.linkURL)) {
      items.push({ label: "🐴 Enviar a aMule en la Pi", click: () => forwardEd2k(p.linkURL) });
      items.push({ label: "Copiar enlace ed2k://", click: () => clipboard.writeText(p.linkURL) });
    }
    if (p.isEditable) items.push({ role: "cut", label: "Cortar" }, { role: "copy", label: "Copiar" }, { role: "paste", label: "Pegar" });
    else if (p.selectionText) items.push({ role: "copy", label: "Copiar" });
    if (items.length) Menu.buildFromTemplate(items).popup();
  });
}

function createWindow(port) {
  win = new BrowserWindow({
    width: 1280,
    height: 860,
    minWidth: 720,
    minHeight: 540,
    title: "BuscaMule ES",
    backgroundColor: "#0f1115",
    icon: path.join(__dirname, "icon.png"),
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      webviewTag: true,
    },
  });

  const local = `http://127.0.0.1:${port}`;
  win.loadURL(local + "/");
  attachContextMenu(win.webContents);

  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^ed2k:\/\//i.test(url)) forwardEd2k(url);
    else if (url.startsWith("http")) shell.openExternal(url);
    return { action: "deny" };
  });
}

// Interceptar cualquier enlace ed2k:// dentro del <webview> de Hispashare
app.on("web-contents-created", (_e, contents) => {
  if (contents.getType() !== "webview") return;
  attachContextMenu(contents);

  contents.on("will-navigate", (ev, url) => {
    if (/^ed2k:\/\//i.test(url)) {
      ev.preventDefault();
      forwardEd2k(url);
    }
  });
  contents.setWindowOpenHandler(({ url }) => {
    if (/^ed2k:\/\//i.test(url)) {
      forwardEd2k(url);
      return { action: "deny" };
    }
    if (url.startsWith("https://www.hispashare.") || url.startsWith("http://www.hispashare.")) {
      contents.loadURL(url);
      return { action: "deny" };
    }
    if (url.startsWith("http")) shell.openExternal(url);
    return { action: "deny" };
  });
});

const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (win) {
      if (win.isMinimized()) win.restore();
      win.focus();
    }
  });

  app.whenReady().then(async () => {
    Menu.setApplicationMenu(
      Menu.buildFromTemplate([
        {
          label: "Ver",
          submenu: [
            { role: "reload", label: "Recargar" },
            { role: "zoomIn", label: "Ampliar" },
            { role: "zoomOut", label: "Reducir" },
            { role: "resetZoom", label: "Tamaño normal" },
            { role: "togglefullscreen", label: "Pantalla completa" },
            { role: "toggleDevTools", label: "Herramientas de desarrollo" },
          ],
        },
        { role: "quit", label: "Salir" },
      ])
    );
    try {
      createWindow(await startServer());
    } catch (e) {
      dialog.showErrorBox("BuscaMule ES", e.message);
      app.quit();
    }
  });

  app.on("window-all-closed", () => app.quit());
  app.on("will-quit", () => server && server.kill());
}
