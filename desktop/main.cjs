// The Zwans desktop app: a window around `zwans serve`.
//
// It runs the Zwans installed from this checkout, on a free port, from the checkout's folder
// (so the server finds its .env and eval reports), and stops it on quit. Everything you see
// is the web UI in web/out; what it adds is in preload.cjs: a folder picker, and keeping the
// window's buttons and the page's top strip in step when the page is zoomed.

const { app, BrowserWindow, dialog, ipcMain, screen, shell } = require("electron");
const { execFileSync, spawn } = require("node:child_process");
const fs = require("node:fs");
const net = require("node:net");
const os = require("node:os");
const path = require("node:path");

const CONDA_ROOTS = [
  "/opt/homebrew/Caskroom/miniforge/base",
  path.join(os.homedir(), "miniforge3"),
  path.join(os.homedir(), "miniconda3"),
  path.join(os.homedir(), "anaconda3"),
];
const READY_TIMEOUT_MS = 30_000;
const STOP_TIMEOUT_MS = 3_000;
const LOG_CHARS = 4_000; // of the server's output, kept to show if it fails
const SHOWING_PX = 100; // how much of a restored window must be on a screen to grab it
const SNAP_PX = 6; // how near a screen's side the pointer must be to snap the window there
const SETTLE_MS = 250; // how long the window must stay still at a side before it snaps
const BUTTONS_X = 22; // the window's buttons, from its left
const BAR_PX = 60; // the strip they sit in, at the top of the web UI
// How tall macOS draws them: 14px since macOS 26 (Darwin 25), 12 before.
const BUTTON_PX = Number(os.release().split(".")[0]) >= 25 ? 14 : 12;
const buttonsAt = (bar) => ({ x: BUTTONS_X, y: Math.round((bar - BUTTON_PX) / 2) });

let window = null;
let server = null;
let origin = null; // the server's address, the only place the window may go
let log = "";
let quitting = false;

/** The checkout: written into a packed app (`npm run pack`), or the folder above this one. */
function checkout() {
  try {
    return fs.readFileSync(path.join(__dirname, "checkout.txt"), "utf8").trim();
  } catch {
    return path.resolve(__dirname, "..");
  }
}

function boundsFile() {
  return path.join(app.getPath("userData"), "window.json");
}

/** The window's size from last time, and its place too if that is still on a screen. */
function savedBounds() {
  try {
    const { x, y, width, height } = JSON.parse(fs.readFileSync(boundsFile(), "utf8"));
    if (![x, y, width, height].every(Number.isFinite)) return {};
    const area = screen.getDisplayMatching({ x, y, width, height }).workArea;
    const reachable =
      x + width > area.x + SHOWING_PX &&
      x < area.x + area.width - SHOWING_PX &&
      y >= area.y &&
      y < area.y + area.height - SHOWING_PX;
    return reachable ? { x, y, width, height } : { width, height };
  } catch {
    return {}; // no file yet, or not one of ours
  }
}

function saveBounds() {
  if (!window || window.isDestroyed()) return;
  try {
    // The size it returns to, not a maximized or full-screen one.
    fs.writeFileSync(boundsFile(), JSON.stringify(window.getNormalBounds()));
  } catch {
    // Next time it opens at the default size.
  }
}

/** The half of the screen a window dropped at this pointer position snaps to, or null. */
function snapTarget(pointer) {
  const display = screen.getDisplayNearestPoint(pointer);
  const { bounds, workArea } = display;
  const half = Math.floor(workArea.width / 2);
  if (pointer.x <= bounds.x + SNAP_PX) {
    return { x: workArea.x, y: workArea.y, width: half, height: workArea.height };
  }
  if (pointer.x >= bounds.x + bounds.width - 1 - SNAP_PX) {
    const width = workArea.width - half;
    return { x: workArea.x + half, y: workArea.y, width, height: workArea.height };
  }
  return null;
}

/** Drag the window to the left side of the screen and it fills the left half; to the right
 * side, the right half. Drag a snapped window away and it gets back the size it had. Windows
 * does this itself; macOS and Linux get it here.
 *
 * Electron can't tell when the mouse button comes up on a window being dragged, and on macOS
 * "moved" fires all through the drag, so the window snaps once it has stopped moving for a
 * moment with the pointer at a side. */
function snapToHalves(win, settleMs = SETTLE_MS) {
  if (process.platform === "win32") return;
  let before = null; // the size it had before it snapped, while it's snapped
  let placed = null; // bounds this code just set, whose own move events are ignored
  let timer = null;
  const same = (a, b) =>
    a && b && a.x === b.x && a.y === b.y && a.width === b.width && a.height === b.height;
  const place = (bounds) => {
    placed = bounds;
    win.setBounds(bounds, true);
  };
  const settle = () => {
    timer = null;
    if (win.isDestroyed() || win.isMaximized() || win.isFullScreen()) return;
    const target = snapTarget(screen.getCursorScreenPoint());
    if (!target) return;
    if (!before) before = win.getBounds();
    place(target);
  };
  win.on("move", () => {
    const now = win.getBounds();
    if (same(now, placed)) return;
    placed = null;
    if (before && now.width !== before.width) {
      // Pulled off a side: back to its old size, still under the pointer where it's held.
      const pointer = screen.getCursorScreenPoint();
      const share = Math.min(1, Math.max(0, (pointer.x - now.x) / now.width));
      const x = Math.round(pointer.x - share * before.width);
      const restored = { x, y: now.y, width: before.width, height: before.height };
      before = null;
      place(restored);
    }
    clearTimeout(timer);
    timer = setTimeout(settle, settleMs);
  });
}

/** The PATH of a login shell: an app started from the Dock gets only a minimal one, and the
 * agent's commands need the same tools as in a terminal. */
function loginPath() {
  const shellPath = process.env.SHELL || "/bin/zsh";
  try {
    const output = execFileSync(shellPath, ["-ilc", 'printf "\\n%s" "$PATH"'], {
      encoding: "utf8",
      stdio: ["ignore", "pipe", "ignore"],
      timeout: 5_000,
    });
    return output.split("\n").pop();
  } catch {
    return process.env.PATH ?? "";
  }
}

/** The zwans program: $ZWANS_BIN, then a conda env named zwans, then PATH. */
function findZwans(searchPath) {
  const candidates = [
    process.env.ZWANS_BIN,
    ...CONDA_ROOTS.map((root) => path.join(root, "envs", "zwans", "bin", "zwans")),
    ...searchPath.split(path.delimiter).map((folder) => path.join(folder, "zwans")),
  ];
  return candidates.find((file) => file && fs.existsSync(file)) ?? null;
}

function freePort() {
  return new Promise((resolve, reject) => {
    const probe = net.createServer();
    probe.on("error", reject);
    probe.listen(0, "127.0.0.1", () => {
      const { port } = probe.address();
      probe.close(() => resolve(port));
    });
  });
}

function keepLog(chunk) {
  log = (log + chunk).slice(-LOG_CHARS);
}

/** What the server has printed, without the token in its address line. */
function shownLog() {
  return log.replace(/#token=\S+/g, "").trim();
}

/** Start the server and resolve with its address and token once it answers. */
async function startServer() {
  const searchPath = loginPath();
  const zwans = findZwans(searchPath);
  if (!zwans) {
    throw new Error(`Couldn't find zwans. Install it (pip install -e .) or set ZWANS_BIN.`);
  }
  const port = await freePort();
  log = "";
  const child = spawn(zwans, ["serve", "--port", String(port)], {
    cwd: checkout(),
    env: { ...process.env, PATH: [path.dirname(zwans), searchPath].join(path.delimiter) },
    stdio: ["ignore", "pipe", "pipe"],
  });
  server = child;
  child.stderr.on("data", (chunk) => keepLog(String(chunk)));
  const address = new Promise((resolve) => {
    let printed = "";
    child.stdout.on("data", (chunk) => {
      keepLog(String(chunk));
      printed += chunk;
      const match = printed.match(/(http:\/\/\S+?)\/#token=(\S+)/);
      if (match) resolve({ url: match[1], token: match[2] });
    });
  });
  child.on("exit", (code) => {
    if (server === child) server = null;
    if (!quitting && origin) serverDied(code);
  });

  const deadline = Date.now() + READY_TIMEOUT_MS;
  while (Date.now() < deadline) {
    if (child.exitCode !== null) throw new Error(`zwans serve exited with ${child.exitCode}.`);
    try {
      const health = await fetch(`http://127.0.0.1:${port}/api/health`);
      if (health.ok) return await address;
    } catch {
      // not listening yet
    }
    await new Promise((resolve) => setTimeout(resolve, 100));
  }
  throw new Error("zwans serve didn't start in time.");
}

function stopServer() {
  const child = server;
  if (!child) return Promise.resolve();
  return new Promise((resolve) => {
    const force = setTimeout(() => child.kill("SIGKILL"), STOP_TIMEOUT_MS);
    child.once("exit", () => {
      clearTimeout(force);
      resolve();
    });
    child.kill("SIGINT"); // like Ctrl+C, so `zwans serve` cleans up after itself
  });
}

async function open() {
  origin = null;
  await window.loadFile(path.join(__dirname, "starting.html"));
  let address;
  try {
    address = await startServer();
  } catch (error) {
    await stopServer();
    return failed(error.message);
  }
  origin = new URL(address.url).origin;
  await window.loadURL(`${address.url}/#token=${address.token}`);
}

async function failed(message) {
  const detail = shownLog();
  const { response } = await dialog.showMessageBox(window, {
    type: "error",
    message: "Zwans couldn't start",
    detail: detail ? `${message}\n\n${detail}` : message,
    buttons: ["Try again", "Quit"],
  });
  if (response === 0) open();
  else app.quit();
}

function serverDied(code) {
  failed(`The Zwans server stopped unexpectedly (exit code ${code}).`);
}

function openOutside(url) {
  const { protocol } = new URL(url);
  if (protocol === "http:" || protocol === "https:") shell.openExternal(url);
}

/** Links in the agent's replies open in the browser; this window stays on the server. */
function keepWindowHome(contents) {
  contents.setWindowOpenHandler(({ url }) => {
    openOutside(url);
    return { action: "deny" };
  });
  contents.on("will-navigate", (event, url) => {
    if (origin && new URL(url).origin === origin) return;
    event.preventDefault();
    openOutside(url);
  });
}

function createWindow() {
  const mac = process.platform === "darwin";
  // A packed app carries its icon (icon.icns); run with `npm start`, the Dock would show
  // Electron's own unless it's given ours.
  if (mac && !app.isPackaged) app.dock?.setIcon(path.join(__dirname, "icon.png"));
  window = new BrowserWindow({
    width: 1320,
    height: 880,
    ...savedBounds(),
    // Small enough for half of any screen, and a third of most: macOS won't tile a window
    // narrower than this, so a larger one turns "half" into more than half.
    minWidth: 480,
    minHeight: 480,
    title: "Zwans",
    // On macOS: no title bar, the window buttons over the sidebar, and the desktop blurred
    // behind the page (the web UI leaves room for the buttons when it sees the app).
    ...(mac && {
      titleBarStyle: "hiddenInset",
      trafficLightPosition: buttonsAt(BAR_PX),
      vibrancy: "under-window",
      visualEffectState: "followWindow",
      backgroundColor: "#00000000",
    }),
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  keepWindowHome(window.webContents);
  snapToHalves(window);
  window.on("page-title-updated", (event) => event.preventDefault());
  window.on("close", saveBounds);
  window.on("closed", () => {
    window = null;
  });
  open();
}

// The strip gets taller on screen when the page is zoomed in; the buttons stay centred in it.
ipcMain.on("bar-height", (event, height) => {
  if (process.platform !== "darwin" || !window || event.sender !== window.webContents) return;
  if (typeof height !== "number" || !(height >= BAR_PX && height <= 400)) return;
  window.setWindowButtonPosition(buttonsAt(height));
});

ipcMain.handle("pick-folder", async (event) => {
  if (!origin || new URL(event.senderFrame.url).origin !== origin) return null;
  const result = await dialog.showOpenDialog(window, {
    properties: ["openDirectory", "createDirectory"],
  });
  return result.canceled ? null : result.filePaths[0];
});

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (window) {
      if (window.isMinimized()) window.restore();
      window.focus();
    }
  });
  app.whenReady().then(createWindow);
  // Closing the window ends the app: the sessions live in its server.
  app.on("window-all-closed", () => app.quit());
  app.on("before-quit", (event) => {
    quitting = true;
    if (!server) return;
    event.preventDefault();
    stopServer().then(() => app.quit());
  });
}
