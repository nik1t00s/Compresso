const fs = require("node:fs");
const path = require("node:path");
const root = path.resolve(__dirname, "..");
const entries = [
  "__pycache__",
  "backend/__pycache__",
  "tests/__pycache__",
  ".pytest_cache",
  "assets/exe-check.png",
  "test-results",
  "playwright-report",
  "node_modules/.vite",
  "dist/builder-debug.yml",
  "dist/builder-effective-config.yaml",
];
if (process.argv.includes("--after-build")) entries.push("renderer", "build");
if (process.argv.includes("--deps")) entries.push("node_modules", ".build-env");
for (const entry of entries) {
  const target = path.resolve(root, entry);
  const relative = path.relative(root, target);
  if (!relative || relative.startsWith("..") || path.isAbsolute(relative))
    throw new Error("Cleanup escaped project");
  if (fs.existsSync(target)) {
    const stat = fs.lstatSync(target);
    if (stat.isSymbolicLink()) continue;
    function verifyChildren(directory) {
      for (const item of fs.readdirSync(directory, {withFileTypes:true})) {
        const child = path.join(directory,item.name);
        if(fs.lstatSync(child).isSymbolicLink()) throw Error("Linked cleanup path: " + child);
        if(item.isDirectory()) verifyChildren(child);
      }
    }
    if(stat.isDirectory()) verifyChildren(target);
    fs.rmSync(target, { recursive: stat.isDirectory(), force: true });
    console.log("Removed generated artifact:", entry);
  }
}
