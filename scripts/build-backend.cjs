const { spawnSync } = require("node:child_process");
const path = require("node:path");
const fs = require("node:fs");
const root = path.resolve(__dirname, "..");
const python =
  process.env.COMPRESSO_PYTHON ||
  path.join(root, ".build-env", "Scripts", "python.exe");
if (!fs.existsSync(python))
  throw new Error("Подготовьте .build-env по README перед сборкой backend.");
const result = spawnSync(
  python,
  [
    "-m",
    "PyInstaller",
    "--noconfirm",
    "--clean",
    "--onedir",
    "--name",
    "compresso-backend",
    "--distpath",
    "build/backend",
    "--workpath",
    "build/pyinstaller",
    "--specpath",
    "build",
    "--paths",
    "backend",
    "backend/worker.py",
  ],
  { cwd: root, stdio: "inherit", windowsHide: true },
);
if (result.error) throw result.error;
process.exitCode = result.status || 0;
