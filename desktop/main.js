"use strict";

const { app, BrowserWindow, ipcMain, shell, Menu } = require("electron");
const { spawn } = require("child_process");
const path = require("path");
const net = require("net");
const http = require("http");
const fs = require("fs");

const API_HOST = "127.0.0.1";
const API_PORT = Number(process.env.AB_API_PORT || 8790);
const ROOT = path.join(__dirname, "..");
const isDev = process.argv.includes("--dev");

let apiProcess = null;
let win = null;

// ------------------------------------------------------------------ backend
function portOpen(host, port) {
  return new Promise((resolve) => {
    const sock = net.connect({ host, port });
    const done = (v) => { sock.destroy(); resolve(v); };
    sock.once("connect", () => done(true));
    sock.once("error", () => done(false));
    sock.setTimeout(700, () => done(false));
  });
}

function apiAlive() {
  return new Promise((resolve) => {
    const req = http.get({ host: API_HOST, port: API_PORT, path: "/api/health", timeout: 900 }, (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on("error", () => resolve(false));
    req.on("timeout", () => { req.destroy(); resolve(false); });
  });
}

function pythonCmd() {
  // Ưu tiên Python trong .venv của dự án để có đủ thư viện đã cài
  const venv =
    process.platform === "win32"
      ? path.join(ROOT, ".venv", "Scripts", "python.exe")
      : path.join(ROOT, ".venv", "bin", "python");
  if (fs.existsSync(venv)) return venv;
  return process.platform === "win32" ? "python" : "python3";
}

async function startBackend() {
  if (await apiAlive()) {
    console.log("[main] backend đã chạy sẵn");
    return;
  }
  console.log("[main] khởi động backend Python...");
  apiProcess = spawn(pythonCmd(), ["server.py", "--port", String(API_PORT)], {
    cwd: ROOT,
    env: { ...process.env, PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8" },
    windowsHide: true,
  });

  const logDir = path.join(ROOT, "data", "logs");
  fs.mkdirSync(logDir, { recursive: true });
  const out = fs.createWriteStream(path.join(logDir, "backend.log"), { flags: "a" });
  apiProcess.stdout.pipe(out);
  apiProcess.stderr.pipe(out);
  apiProcess.on("exit", (code) => {
    console.log("[main] backend thoát:", code);
    apiProcess = null;
  });

  for (let i = 0; i < 60; i++) {
    if (await apiAlive()) {
      console.log("[main] backend sẵn sàng");
      return;
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  console.warn("[main] backend chưa sẵn sàng — UI vẫn mở");
}

function stopBackend() {
  if (!apiProcess) return;
  try {
    if (process.platform === "win32") {
      spawn("taskkill", ["/PID", String(apiProcess.pid), "/T", "/F"], { windowsHide: true });
    } else {
      apiProcess.kill("SIGTERM");
    }
  } catch (e) {
    console.error("[main] không dừng được backend:", e.message);
  }
  apiProcess = null;
}

// ------------------------------------------------------------------ window
function createWindow() {
  win = new BrowserWindow({
    width: 1400,
    height: 880,
    minWidth: 1080,
    minHeight: 640,
    show: false,
    backgroundColor: "#16181c",
    autoHideMenuBar: true,
    title: "AUTO BUY",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
    },
  });

  // Tắt cache HTTP/disk để sửa ui/*.js là thấy ngay, không phải xoá
  // %APPDATA%\auto-buy mỗi lần. Nếu vẫn còn bản cũ: chạy với --clear-cache.
  if (process.argv.includes("--clear-cache")) {
    try {
      win.webContents.session.clearCache();
      win.webContents.session.clearStorageData({ storages: ["cachestorage", "shadercache"] });
    } catch {
      /* ignore */
    }
  }
  win.webContents.session.setCacheSize?.(0);

  win.once("ready-to-show", () => win.show());
  win.loadFile(path.join(ROOT, "ui", "index.html"));

  const send = (channel) => (event, url) => {
    if (url.startsWith("http")) shell.openExternal(url);
  };
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith("http")) shell.openExternal(url);
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (e, url) => {
    if (!url.startsWith("file://")) { e.preventDefault(); shell.openExternal(url); }
  });
  win.on("closed", () => { win = null; });
}

// ------------------------------------------------------------------ ipc
ipcMain.handle("yb:config", () => ({ api: `http://${API_HOST}:${API_PORT}` }));
ipcMain.handle("yb:open-log-folder", () => shell.openPath(path.join(ROOT, "data", "logs")));

// ------------------------------------------------------------------ app
app.whenReady().then(async () => {
  Menu.setApplicationMenu(null);
  await startBackend();
  createWindow();

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on("window-all-closed", () => {
  stopBackend();
  if (process.platform !== "darwin") app.quit();
});

app.on("before-quit", stopBackend);
process.on("exit", stopBackend);
