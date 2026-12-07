const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"),
  os = require("node:os"),
  path = require("node:path");
const { ImportQueue, parseImport } = require("../desktop/imports.cjs");
test("only one absolute file and dedicated reply pipe are accepted", () => {
  const file = path.resolve("file.mp4");
  const args = [
    `--import-file=${file}`,
    String.raw`--import-reply=\\.\pipe\fluxgrab-compresso-12345678-1234-1234-1234-123456789012`,
  ];
  assert.equal(parseImport(args).reply, args[1].slice(15));
  assert.equal(parseImport(["--import-file=relative.mp4"]).valid, false);
  assert.equal(parseImport([...args, "--import-file=" + file]).valid, false);
  assert.equal(
    parseImport([args[0], "--import-reply=\\evil\pipe"]).reply,
    null,
  );
});
test("imports inspect without starting work, queue serially, drain exactly once and recover from errors", async () => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), "compresso-import-unit-"));
  try {
    const file = path.join(temp, "русский & file.mp4");
    fs.writeFileSync(file, "fixture");
    const notifications = [];
    let calls = 0;
    const queue = new ImportQueue(
      async (paths) => {
        calls++;
        return { files: [{ path: paths[0] }], warnings: [] };
      },
      (...args) => notifications.push(args),
      async () => {},
    );
    await queue.receive(["--import-file=" + path.join(temp, "missing.mp4")]);
    assert.equal(calls, 0);
    assert(notifications[0][1]);
    await Promise.all([
      queue.receive(["--import-file=" + file]),
      queue.receive(["--import-file=" + file]),
    ]);
    assert.equal(calls, 2);
    assert.equal(queue.take().files.length, 2);
    assert.equal(queue.take().files.length, 0);
    await queue.receive(["--import-file=" + temp]);
    assert.equal(calls, 2);
  } finally {
    assert(path.resolve(temp).startsWith(path.resolve(os.tmpdir()) + path.sep));
    fs.rmSync(temp, { recursive: true, force: true });
  }
});
