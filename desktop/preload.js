"use strict";

const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("AB_API_READY", true);

ipcRenderer.invoke("yb:config").then((cfg) => {
  window.AB_API = cfg.api;
  window.dispatchEvent(new Event("yb-api-ready"));
});

window.AB_OPEN_LOG = () => ipcRenderer.invoke("yb:open-log-folder");
