const { contextBridge, ipcRenderer, webUtils } = require("electron");
const subscription = (channel, callback) => {
  const handler = (_event, value) => callback(value);
  ipcRenderer.on(channel, handler);
  return () => ipcRenderer.removeListener(channel, handler);
};
contextBridge.exposeInMainWorld("compresso", {
  takeImports: () => ipcRenderer.invoke("imports:take"),
  onImports: (callback) => subscription("imports:available", callback),
  bootstrap: () => ipcRenderer.invoke("app:bootstrap"),
  preferences: (patch) => ipcRenderer.invoke("preferences:save", patch),
  pickFiles: () => ipcRenderer.invoke("files:pick"),
  pickFolder: () => ipcRenderer.invoke("folder:pick"),
  inspect: (paths) => ipcRenderer.invoke("files:inspect", paths),
  pathForFile: (file) => webUtils.getPathForFile(file),
  pickOutput: () => ipcRenderer.invoke("output:pick"),
  start: (params) => ipcRenderer.invoke("job:start", params),
  cancel: () => ipcRenderer.invoke("job:cancel"),
  snapshot: () => ipcRenderer.invoke("job:snapshot"),
  reveal: (file) => ipcRenderer.invoke("result:show", file),
  openOutput: () => ipcRenderer.invoke("output:open"),
  onJob: (callback) => subscription("job:changed", callback),
  onError: (callback) => subscription("backend:error", callback),
});
