// What the web UI can ask of the desktop app. It sees only this, not Node or Electron.

const { contextBridge, ipcRenderer, webFrame } = require("electron");

contextBridge.exposeInMainWorld("zwansDesktop", {
  pickFolder: () => ipcRenderer.invoke("pick-folder"),
  // The window's buttons don't zoom with the page, so the page asks how far it's zoomed, leaves
  // them that much room, and says how tall its top strip came out (px on screen).
  zoom: () => webFrame.getZoomFactor(),
  setBarHeight: (height) => ipcRenderer.send("bar-height", height),
});
