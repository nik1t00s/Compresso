const fs = require("node:fs");
const path = require("node:path");
const net = require("node:net");
const replyPattern = /^\\\\\.\\pipe\\fluxgrab-compresso-[0-9a-f-]{36}$/i;
function parseImport(argv) {
  const files = argv.filter((arg) => arg.startsWith("--import-file="));
  if (!files.length) return null;
  const file = files[0].slice(14);
  const reply = argv
    .find((arg) => arg.startsWith("--import-reply="))
    ?.slice(15);
  return {
    file,
    reply: replyPattern.test(reply || "") ? reply : null,
    valid: files.length === 1 && path.isAbsolute(file),
  };
}
function acknowledge(request, data) {
  if (!request.reply) return;
  const socket = net.createConnection(request.reply);
  socket.setTimeout(3000, () => socket.destroy());
  socket.on("error", () => socket.destroy());
  socket.on("connect", () =>
    socket.end(JSON.stringify({ file: request.file, ...data }) + "\n"),
  );
}
async function validateMedia(file) {
  if (!/\.(mp4|mkv|mov|avi|wmv|flv|webm|m4v|ts|mpeg|mpg)$/i.test(file)) return;
  const execFile = require("node:util").promisify(
    require("node:child_process").execFile,
  );
  let stdout;
  try {
    ({ stdout } = await execFile(
      "ffprobe",
      [
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=codec_type",
        "-of",
        "csv=p=0",
        file,
      ],
      { windowsHide: true, timeout: 15000, maxBuffer: 65536 },
    ));
  } catch {
    throw Error(
      "Не удалось проверить видео. Проверьте файл и наличие FFprobe.",
    );
  }
  if (stdout.trim() !== "video")
    throw Error(
      "В файле нет видеодорожки. Compresso не сжимает отдельное аудио.",
    );
}
class ImportQueue {
  constructor(inspect, notify, validate = validateMedia) {
    this.validate = validate;
    this.inspect = inspect;
    this.notify = notify;
    this.pending = [];
    this.chain = Promise.resolve();
  }
  receive(argv) {
    const request = parseImport(argv);
    if (!request) return;
    this.chain = this.chain.then(async () => {
      try {
        if (!request.valid || !fs.statSync(request.file).isFile())
          throw Error("Переданный файл не найден.");
        if (this.pending.length >= 50)
          throw Error("В очереди передачи уже 50 файлов.");
        await this.validate(request.file);
        const result = await this.inspect([request.file]);
        if (!result.files.length || result.warnings.length)
          throw Error(
            result.warnings.join("\n") || "Формат не поддерживается Compresso.",
          );
        this.pending.push(result);
        this.notify(this.pending.length);
        acknowledge(request, { ok: true });
      } catch (e) {
        acknowledge(request, { ok: false, error: e.message });
        this.notify(this.pending.length, e.message);
      }
    });
    return this.chain;
  }
  take() {
    const result = {
      files: this.pending.flatMap((r) => r.files),
      warnings: [],
    };
    this.pending = [];
    return result;
  }
}
module.exports = { parseImport, acknowledge, ImportQueue };
