const { test, expect, _electron: electron } = require("@playwright/test");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { execFileSync } = require("node:child_process");
const root = path.resolve(__dirname, "../..");
let app, page, temporary, photo, clip, output;
let errors;
test.beforeEach(async () => {
  temporary = fs.mkdtempSync(path.join(os.tmpdir(), "compresso-e2e-"));
  output = path.join(temporary, "output");
  fs.mkdirSync(output);
  photo = path.join(temporary, "studio.png");
  clip = path.join(temporary, "motion.mp4");
  execFileSync(
    "ffmpeg",
    [
      "-v",
      "error",
      "-f",
      "lavfi",
      "-i",
      "testsrc2=size=1200x600:rate=1",
      "-frames:v",
      "1",
      photo,
    ],
    { windowsHide: true },
  );
  execFileSync(
    "ffmpeg",
    [
      "-v",
      "error",
      "-f",
      "lavfi",
      "-i",
      "testsrc2=size=320x180:rate=24",
      "-t",
      "2",
      "-c:v",
      "libx264",
      "-preset",
      "ultrafast",
      clip,
    ],
    { windowsHide: true },
  );
  app = await electron.launch({
    executablePath: process.env.COMPRESSO_EXECUTABLE || require("electron"),
    args: [
      ...(process.env.COMPRESSO_EXECUTABLE ? [] : [root]),
      `--profile-dir=${path.join(temporary, "profile")}`,
    ],
  });
  page = await app.firstWindow();
  errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await expect(
    page.getByRole("heading", { name: "Сжатие файлов", exact: true }),
  ).toBeVisible();
  await expect
    .poll(() =>
      page.evaluate(async () => !!(await window.compresso.bootstrap()).health),
    )
    .toBe(true);
  await page.evaluate(
    (output) => window.compresso.preferences({ output }),
    output,
  );
  await app.evaluate(({ dialog }, output) => {
    dialog.showOpenDialog = async () => ({
      canceled: false,
      filePaths: [output],
    });
  }, output);
  await page.getByRole("button", { name: "Изменить", exact: true }).click();
});
test.afterEach(async () => {
  if (app) await app.close();
  expect(errors).toEqual([]);
  const resolved = path.resolve(temporary);
  if (
    !resolved.startsWith(path.resolve(os.tmpdir()) + path.sep) ||
    !path.basename(resolved).startsWith("compresso-e2e-")
  )
    throw new Error("Unsafe cleanup");
  fs.rmSync(resolved, { recursive: true, force: true });
});
async function add(paths) {
  await page.getByTestId("drop-files").setInputFiles(paths);
  await expect(
    page.getByRole("button", { name: "Сжать файлы", exact: true }),
  ).toBeEnabled();
}
async function complete() {
  await page.getByRole("button", { name: "Сжать файлы", exact: true }).click();
  await expect
    .poll(
      () =>
        page.evaluate(async () => (await window.compresso.snapshot())?.status),
      { timeout: 30000 },
    )
    .toBe("completed");
  return page.evaluate(() => window.compresso.snapshot());
}

test("native file paths, image resize, result links and collision safety", async () => {
  const original = fs.readFileSync(photo);
  fs.writeFileSync(
    path.join(output, "studio_compressed.jpg"),
    "existing result",
  );
  await add([photo]);
  await page
    .getByRole("group", { name: "Параметры для" })
    .getByRole("button", { name: "Фото", exact: true })
    .click();
  await page.getByLabel("Длинная сторона").selectOption("800");
  const job = await complete();
  expect(job.items[0].status).toBe("success");
  expect(path.basename(job.items[0].output)).toBe("studio_compressed_2.jpg");
  expect(fs.readFileSync(photo)).toEqual(original);
  const report = JSON.parse(
    execFileSync(
      "ffprobe",
      ["-v", "error", "-show_streams", "-of", "json", job.items[0].output],
      { encoding: "utf8", windowsHide: true },
    ),
  );
  expect(report.streams[0].width).toBe(800);
  expect(report.streams[0].height).toBe(400);
  await page
    .getByRole("navigation")
    .getByRole("button", { name: /Результаты/ })
    .click();
  await expect(page.getByText("studio_compressed_2.jpg")).toBeVisible();
  await app.evaluate(({ shell }) => {
    shell.showItemInFolder = () => {};
    shell.openPath = async () => "";
  });
  await page.getByLabel("Показать результат studio.png").click();
  await page
    .getByRole("button", { name: "Открыть папку", exact: true })
    .click();
});
test("actual video compression and filter selection", async () => {
  await add([photo, clip]);
  await page
    .getByRole("group", { name: "Тип файлов" })
    .getByRole("button", { name: "Видео", exact: true })
    .click();
  const job = await complete();
  expect(job.items).toHaveLength(1);
  expect(job.items[0].name).toBe("motion.mp4");
  expect(job.items[0].status).toBe("success");
  expect(fs.statSync(job.items[0].output).size).toBeGreaterThan(0);
});
test("bad image does not stop the remaining queue", async () => {
  const corrupt = path.join(temporary, "broken.jpg");
  fs.writeFileSync(corrupt, "bad image");
  await add([corrupt, photo]);
  const job = await complete();
  expect(job.items.map((item) => item.status)).toEqual(["error", "success"]);
  await expect(page.getByText(/Готово с ошибками/).first()).toBeVisible();
  expect(
    fs.readdirSync(output).filter((name) => name.startsWith(".compresso-")),
  ).toEqual([]);
});
test("native picker, folder import and duplicate prevention", async () => {
  await app.evaluate(({ dialog }, photo) => {
    dialog.showOpenDialog = async () => ({
      canceled: false,
      filePaths: [photo],
    });
  }, photo);
  await page
    .getByRole("button", { name: "Добавить файлы", exact: true })
    .click();
  await expect(page.getByLabel("Выбрать studio.png")).toBeChecked();
  await page
    .getByRole("button", { name: "Добавить файлы", exact: true })
    .click();
  await expect(page.locator(".file-row")).toHaveCount(1);
  await app.evaluate(({ dialog }, folder) => {
    dialog.showOpenDialog = async () => ({
      canceled: false,
      filePaths: [folder],
    });
  }, temporary);
  await page.getByRole("button", { name: "Папка с фото", exact: true }).click();
  await expect(page.locator(".file-row")).toHaveCount(1);
  await expect(page.getByLabel("Выбрать motion.mp4")).toHaveCount(0);
});
test("cancel real ffmpeg work and retain original", async () => {
  const long = path.join(temporary, "long.mp4");
  execFileSync(
    "ffmpeg",
    [
      "-v",
      "error",
      "-f",
      "lavfi",
      "-i",
      "testsrc2=size=1280x720:rate=30",
      "-t",
      "8",
      "-c:v",
      "libx264",
      "-preset",
      "ultrafast",
      long,
    ],
    { windowsHide: true },
  );
  const original = fs.statSync(long).size;
  await add([long]);
  await page.getByRole("button", { name: /Компактно/ }).click();
  await page.getByRole("button", { name: "Сжать файлы", exact: true }).click();
  await page.getByRole("button", { name: "Остановить", exact: true }).click();
  await expect
    .poll(() =>
      page.evaluate(async () => (await window.compresso.snapshot())?.status),
    )
    .toBe("cancelled");
  expect(fs.readdirSync(output)).toEqual([]);
  expect(fs.statSync(long).size).toBe(original);
});
test("light and dark layout at minimum window and zoom", async () => {
  for (const [width, height, zoom] of [
    [1280, 860, 1],
    [1024, 720, 1],
    [900, 640, 1],
    [1280, 860, 1.5],
  ]) {
    await app.evaluate(
      ({ BrowserWindow }, size) => {
        const window = BrowserWindow.getAllWindows()[0];
        window.setSize(size[0], size[1]);
        window.webContents.setZoomFactor(size[2]);
      },
      [width, height, zoom],
    );
    await expect(
      page.getByRole("button", { name: "Добавить файлы", exact: true }),
    ).toBeVisible();
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true);
    const overlap = await page.evaluate(() => {
      const main = document.querySelector("main").getBoundingClientRect(),
        panel = document
          .querySelector(".settings-panel")
          .getBoundingClientRect();
      return (
        Math.max(
          0,
          Math.min(main.right, panel.right) - Math.max(main.left, panel.left),
        ) *
        Math.max(
          0,
          Math.min(main.bottom, panel.bottom) - Math.max(main.top, panel.top),
        )
      );
    });
    expect(overlap).toBe(0);
  }
  await app.evaluate(({ BrowserWindow }) => {
    const window = BrowserWindow.getAllWindows()[0];
    window.setSize(1280, 860);
    window.webContents.setZoomFactor(1);
  });
  await add([photo, clip]);
  const docs = path.join(root, "docs/screenshots");
  fs.mkdirSync(docs, { recursive: true });
  const style =
    ".destination p{font-size:0}.destination p::after{content:'Локальная папка результатов';font-size:10px}";
  await page.screenshot({
    path: path.join(docs, "compression-light.png"),
    style, animations: "disabled",
  });
  await page.getByLabel("Включить тёмную тему").click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.screenshot({
    path: path.join(docs, "compression-dark.png"),
    style, animations: "disabled",
  });
  const preferences = await page.evaluate(
    async () => (await window.compresso.bootstrap()).preferences,
  );
  expect(preferences.theme).toBe("dark");
});
test("bundled backend and isolated renderer", async () => {
  const bootstrap = await page.evaluate(() => window.compresso.bootstrap());
  expect(bootstrap.health.bundled).toBe(!!process.env.COMPRESSO_EXECUTABLE);
  expect(await page.evaluate(() => typeof window.require)).toBe("undefined");
  await expect(
    page.evaluate(() =>
      window.compresso.preferences({ output: "relative/path" }),
    ),
  ).rejects.toThrow(/полный путь/);
});
test("closing an active job supports continuing and orderly shutdown", async () => {
  const long = path.join(temporary, "closing.mp4");
  execFileSync(
    "ffmpeg",
    [
      "-v",
      "error",
      "-f",
      "lavfi",
      "-i",
      "testsrc2=size=1280x720:rate=30",
      "-t",
      "20",
      "-c:v",
      "libx264",
      "-preset",
      "ultrafast",
      long,
    ],
    { windowsHide: true },
  );
  await add([long]);
  await page.getByRole("button", { name: /Компактно/ }).click();
  await page.getByRole("button", { name: "Сжать файлы", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Остановить", exact: true }),
  ).toBeEnabled();
  await expect(
    page.evaluate(async (params) => window.compresso.start(params), {
      paths: [long],
      output,
      video: { mode: "fast" },
      image: {},
    }),
  ).rejects.toThrow(/уже выполняется/);
  const backendPid = await app.evaluate(
    () =>
      process
        ._getActiveHandles()
        .find((handle) =>
          handle.spawnargs?.some((arg) =>
            /worker\.py|compresso-backend\.exe/.test(arg),
          ),
        )?.pid,
  );
  expect(backendPid).toBeGreaterThan(0);
  await app.evaluate(({ dialog, BrowserWindow }) => {
    dialog.showMessageBox = async () => ({ response: 0 });
    BrowserWindow.getAllWindows()[0].close();
  });
  await expect(
    page.getByRole("button", { name: "Остановить", exact: true }),
  ).toBeVisible();
  const closed = app.waitForEvent("close");
  await app.evaluate(({ dialog, BrowserWindow }) => {
    dialog.showMessageBox = async () => ({ response: 1 });
    BrowserWindow.getAllWindows()[0].close();
  });
  await closed;
  app = null;
  await expect
    .poll(() => {
      try {
        process.kill(backendPid, 0);
        return true;
      } catch {
        return false;
      }
    })
    .toBe(false);
  expect(fs.readdirSync(output)).toEqual([]);
  expect(fs.existsSync(long)).toBe(true);
});

