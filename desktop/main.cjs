const { app, BrowserWindow, ipcMain, dialog, shell } = require("electron");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { BackendBridge } = require("./backend-bridge.cjs");
const profile = process.argv.find((arg) => arg.startsWith("--profile-dir="));
if (profile)
  app.setPath("userData", path.resolve(profile.slice("--profile-dir=".length)));
const root = path.resolve(__dirname, "..");
const renderer = path.join(root, "renderer", "index.html");
let window, bridge;
const { ImportQueue } = require("./imports.cjs");
const imports = new ImportQueue(
  (paths) => backend().request("inspect", { paths }),
  (count, error) => {
    if (window && !window.isDestroyed())
      window.webContents.send("imports:available", { count, error });
  },
);
function backend() {
  if (!bridge)
    bridge = new BackendBridge({
      packaged: app.isPackaged,
      root,
      resources: process.resourcesPath,
      onJob: (job) => {
        if (!window.isDestroyed()) window.webContents.send("job:changed", job);
      },
      onError: (error) => {
        if (!window.isDestroyed())
          window.webContents.send("backend:error", error);
      },
    });
  return bridge;
}
function register(channel, handler) {
  ipcMain.removeHandler(channel);
  ipcMain.handle(channel, (event, ...args) => {
    if (
      event.sender !== window.webContents ||
      event.senderFrame?.url !== pathToFileURL(renderer).href
    )
      throw new Error("Недопустимый источник команды.");
    return handler(...args);
  });
}
function settings() {
  const file = path.join(app.getPath("userData"), "preferences.json");
  const defaults = {
    output: path.join(app.getPath("documents"), "Compresso"),
    theme: "light",
  };
  if (!fs.existsSync(file)) return defaults;
  try {
    return { ...defaults, ...JSON.parse(fs.readFileSync(file, "utf8")) };
  } catch {
    return defaults;
  }
}
function savePreferences(patch) {
  const previous = settings();
  if (
    patch.output !== undefined &&
    (typeof patch.output !== "string" || !path.isAbsolute(patch.output))
  )
    throw new Error("Нужен полный путь папки.");
  if (patch.theme !== undefined && !["light", "dark"].includes(patch.theme))
    throw new Error("Неизвестная тема.");
  const next = { ...previous };
  for (const key of ["output", "theme"])
    if (patch[key] !== undefined) next[key] = patch[key];
  fs.mkdirSync(app.getPath("userData"), { recursive: true });
  const file = path.join(app.getPath("userData"), "preferences.json");
  const temporary = file + ".tmp";
  fs.writeFileSync(temporary, JSON.stringify(next));
  fs.renameSync(temporary, file);
  return next;
}
function createWindow() {
  window = new BrowserWindow({
    width: 1280,
    height: 860,
    minWidth: 900,
    minHeight: 640,
    title: "Compresso",
    backgroundColor: "#f7f8fa",
    icon: path.join(root, "assets/icon.ico"),
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });
  window.setMenuBarVisibility(false);
  window.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  window.webContents.on("will-navigate", (event) => event.preventDefault());
  register("app:bootstrap", async () => ({
    preferences: settings(),
    health: await backend().request("health"),
    job: await backend().request("snapshot"),
  }));
  register("imports:take", () => imports.take());
  register("preferences:save", savePreferences);
  register("files:inspect", (paths) => backend().request("inspect", { paths }));
  register("files:pick", async () => {
    const chosen = await dialog.showOpenDialog(window, {
      properties: ["openFile", "multiSelections"],
      filters: [
        {
          name: "Видео и фотографии",
          extensions: [
            "mp4",
            "mkv",
            "mov",
            "avi",
            "wmv",
            "flv",
            "webm",
            "m4v",
            "ts",
            "mpeg",
            "mpg",
            "jpg",
            "jpeg",
            "png",
            "webp",
            "bmp",
            "tif",
            "tiff",
            "heic",
            "heif",
          ],
        },
        { name: "Все файлы", extensions: ["*"] },
      ],
    });
    return chosen.canceled
      ? { files: [], warnings: [] }
      : backend().request("inspect", { paths: chosen.filePaths });
  });
  register("folder:pick", async () => {
    const chosen = await dialog.showOpenDialog(window, {
      properties: ["openDirectory"],
    });
    return chosen.canceled
      ? { files: [], warnings: [] }
      : backend().request("inspect", { paths: chosen.filePaths });
  });
  register("output:pick", async () => {
    const chosen = await dialog.showOpenDialog(window, {
      properties: ["openDirectory", "createDirectory"],
    });
    if (chosen.canceled) return null;
    savePreferences({ output: chosen.filePaths[0] });
    return chosen.filePaths[0];
  });
  register("job:start", (params) => backend().request("start", params));
  register("job:cancel", () => backend().request("cancel"));
  register("job:snapshot", () => backend().request("snapshot"));
  register("result:show", async (file) => {
    if (
      typeof file !== "string" ||
      !path.isAbsolute(file) ||
      !fs.existsSync(file)
    )
      throw new Error("Результат не найден.");
    const results = bridge?.snapshot?.items || [];
    if (!results.some((item) => item.output === file))
      throw new Error("Этот файл не является результатом текущей обработки.");
    shell.showItemInFolder(file);
    return true;
  });
  register("output:open", async () => {
    const folder = bridge?.snapshot?.output_directory || settings().output;
    if (!fs.existsSync(folder))
      throw new Error("Папка появится после первой обработки.");
    const error = await shell.openPath(folder);
    if (error) throw new Error(error);
    return true;
  });
  let closing = false,
    prompt = false;
  window.on("close", async (event) => {
    if (closing) return;
    event.preventDefault();
    if (prompt) return;
    prompt = true;
    const active =
      bridge?.snapshot &&
      ["running", "cancelling"].includes(bridge.snapshot.status);
    if (active) {
      const answer = await dialog.showMessageBox(window, {
        type: "question",
        buttons: ["Продолжить обработку", "Остановить и закрыть"],
        defaultId: 0,
        cancelId: 0,
        message: "Обработка ещё выполняется.",
        detail:
          "Готовые файлы сохранятся, текущий незавершённый результат будет удалён.",
      });
      if (answer.response === 0) {
        prompt = false;
        return;
      }
    }
    if (bridge && !(await bridge.dispose())) {
      prompt = false;
      await dialog.showMessageBox(window, {
        type: "error",
        message: "Не удалось остановить обработчик. Окно осталось открытым.",
      });
      return;
    }
    closing = true;
    window.close();
  });
  window
    .loadFile(renderer)
    .catch((error) =>
      dialog.showErrorBox(
        "Интерфейс не собран",
        "Выполните npm run build.\n" + error.message,
      ),
    );
}
if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on("second-instance", (_event, argv) => {
    if (window && !window.isDestroyed()) {
      if (window.isMinimized()) window.restore();
      window.show();
      window.focus();
    }
    void imports.receive(argv);
  });
  app.whenReady().then(() => {
    createWindow();
    void imports.receive(process.argv);
  });
}
app.on("before-quit", (event) => {
  if (bridge && !bridge.closed) {
    event.preventDefault();
    window.close();
  }
});
app.on("window-all-closed", () => app.quit());
