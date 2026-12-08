const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("buscamule", {
  onEd2k: (cb) => ipcRenderer.on("ed2k", (_e, url) => cb(url)),
});
