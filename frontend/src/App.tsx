import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowDownRight,
  ArrowUpRight,
  Check,
  ChevronRight,
  FileImage,
  FileVideo,
  FolderOpen,
  History,
  Layers3,
  Loader2,
  Minimize2,
  Moon,
  Plus,
  Settings2,
  ShieldCheck,
  Square,
  Sun,
  Terminal,
  Trash2,
  UploadCloud,
  X,
} from "lucide-react";
import type {
  Health,
  ImageSettings,
  Inspect,
  Job,
  MediaFile,
  Preferences,
  VideoSettings,
} from "./types";
import { Settings } from "./Settings";
const baseVideo: VideoSettings = {
  mode: "balanced",
  codec: "H.264",
  preset: "medium",
  resolution: "1080p",
  crf: 24,
  keep_audio: true,
  limit_mb: 0,
};
const baseImage: ImageSettings = {
  quality: 82,
  max_dimension: 0,
  convert_to_jpg: true,
  keep_metadata: false,
};
const live = (job: Job | null) =>
  !!job && ["running", "cancelling"].includes(job.status);
export function size(value: number) {
  if (value < 1024) return `${value} Б`;
  const units = ["КБ", "МБ", "ГБ"];
  let index = -1;
  do {
    value /= 1024;
    index++;
  } while (value >= 1024 && index < 2);
  return `${value.toLocaleString("ru-RU", { maximumFractionDigits: 1 })} ${units[index]}`;
}
export function App() {
  const api = window.compresso;
  const [incoming, setIncoming] = useState(0);
  const [received, setReceived] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [preferences, setPreferences] = useState<Preferences>({
    output: "",
    theme: "light",
  });
  const [health, setHealth] = useState<Health | null>(null);
  const [files, setFiles] = useState<MediaFile[]>([]);
  const [checked, setChecked] = useState<Set<string>>(new Set());
  const [video, setVideo] = useState(baseVideo);
  const [image, setImage] = useState(baseImage);
  const [tab, setTab] = useState("video");
  const [view, setView] = useState("queue");
  const [mode, setMode] = useState("all");
  const [job, setJob] = useState<Job | null>(null);
  const [dragging, setDragging] = useState(false);
  const [logs, setLogs] = useState(false);
  const lock = useRef(false);
  const jobRef = useRef<Job | null>(null);
  const dropInput = useRef<HTMLInputElement>(null);
  const active = live(job);
  const acceptJob = useCallback((next: Job | null) => {
    if (!next) return;
    setJob((old) =>
      old?.id === next.id && old.revision >= next.revision ? old : next,
    );
    jobRef.current = next;
  }, []);
  async function action(task: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError("");
    try {
      await task();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  const boot = useCallback(async () => {
    if (!api) {
      setError(
        "Для локальной обработки откройте Compresso.exe. В браузере desktop API недоступен.",
      );
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const data = await api.bootstrap();
      setPreferences(data.preferences);
      setHealth(data.health);
      acceptJob(data.job);
      if (data.job) {
        setFiles(data.job.items);
        setChecked(new Set(data.job.items.map((item) => item.path)));
      }
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [api, acceptJob]);
  useEffect(() => {
    void boot();
  }, [boot]);
  useEffect(() => {
    document.documentElement.dataset.theme = preferences.theme;
  }, [preferences.theme]);
  useEffect(() => {
    if (!api) return;
    const offJob = api.onJob(acceptJob);
    const offError = api.onError((error) => {
      setError(error);
      setJob((old) => (old ? { ...old, status: "cancelled" } : old));
    });
    return () => {
      offJob();
      offError();
    };
  }, [api, acceptJob]);
  function merge(result: Inspect) {
    setFiles((old) => {
      const known = new Set(old.map((item) => item.path));
      return [...old, ...result.files.filter((item) => !known.has(item.path))];
    });
    setChecked(
      (old) => new Set([...old, ...result.files.map((item) => item.path)]),
    );
    if (result.warnings.length) setError(result.warnings.join("\n"));
  }
  useEffect(() => {
    if (!api) return;
    return api.onImports(({ count, error }) => {
      setIncoming(count);
      if (error) setError(error);
    });
  }, [api]);
  useEffect(() => {
    if (!api || loading || busy || active) return;
    let disposed = false;
    void api
      .takeImports()
      .then((result) => {
        if (!result.files.length) return;
        // Taking is synchronous in main; keep the returned files even if state changed.
        merge(result);
        setReceived(true);
        setView("queue");
        setMode("all");
        if (!disposed) setIncoming(0);
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
    return () => {
      disposed = true;
    };
  }, [api, loading, busy, active, incoming]);
  function choose(folder = false) {
    void action(async () =>
      merge(await (folder ? api!.pickFolder() : api!.pickFiles())),
    );
  }
  function remove(path: string) {
    setFiles((old) => old.filter((item) => item.path !== path));
    setChecked((old) => {
      const next = new Set(old);
      next.delete(path);
      return next;
    });
  }
  function theme() {
    void action(async () =>
      setPreferences(
        await api!.preferences({
          theme: preferences.theme === "light" ? "dark" : "light",
        }),
      ),
    );
  }
  async function importFiles(dropped: File[]) {
    if (active) return;
    await action(async () => {
      const paths = dropped
        .map((file) => api!.pathForFile(file))
        .filter(Boolean);
      if (!paths.length)
        throw new Error(
          "Не удалось получить пути. Используйте «Добавить файлы».",
        );
      merge(await api!.inspect(paths));
    });
  }
  const selected = files.filter(
    (file) => checked.has(file.path) && (mode === "all" || file.kind === mode),
  );
  const displayed = files.filter(
    (file) => mode === "all" || file.kind === mode,
  );
  const success = job?.items.filter((item) => item.status === "success") || [];
  const failures = job?.items.filter((item) => item.status === "error") || [];
  const before = success.reduce((total, item) => total + (item.before || 0), 0);
  const after = success.reduce((total, item) => total + (item.after || 0), 0);
  const total = selected.reduce((sum, file) => sum + file.size, 0);
  const needsFfmpeg = selected.some(
    (item) => item.kind === "video" || /\.hei[cf]$/i.test(item.path),
  );
  const missingTools =
    needsFfmpeg &&
    (!health?.ffmpeg ||
      (selected.some((item) => item.kind === "video") && !health?.ffprobe));
  const start = () =>
    void action(async () => {
      acceptJob(
        await api!.start({
          paths: selected.map((item) => item.path),
          output: preferences.output,
          video,
          image,
        }),
      );
      setLogs(false);
    });
  function statusText() {
    if (job?.status === "cancelling") return "Останавливаем обработку…";
    if (active) return `Обрабатываем · ${job?.progress || 0}%`;
    if (job?.status === "cancelled") return "Обработка остановлена";
    if (job?.status === "completed")
      return failures.length
        ? `Готово с ошибками: ${failures.length}`
        : `Готово · ${success.length} файлов`;
    return "Готов к работе";
  }
  const statusNames = {
    queued: "В очереди",
    running: "Обработка",
    success: "Готово",
    error: "Ошибка",
    cancelled: "Остановлен",
  };
  return (
    <div className="app">
      <aside className="navigation">
        <div className="brand">
          <span className="brand-icon">
            <Minimize2 size={23} />
          </span>
          <div>
            Compresso<small>Меньше размер файла</small>
          </div>
        </div>
        <nav aria-label="Навигация">
          <button
            className={view === "queue" ? "active" : ""}
            onClick={() => setView("queue")}
          >
            <Layers3 size={18} />
            Сжатие{files.length > 0 && <span>{files.length}</span>}
          </button>
          <button
            className={view === "results" ? "active" : ""}
            onClick={() => setView("results")}
          >
            <History size={18} />
            Результаты{success.length > 0 && <span>{success.length}</span>}
          </button>
          <button
            className={view === "tools" ? "active" : ""}
            onClick={() => setView("tools")}
          >
            <Settings2 size={18} />
            Приложение
          </button>
        </nav>
        <div className="privacy">
          <ShieldCheck size={19} />
          <strong>Только на компьютере</strong>
          <p>Файлы никуда не загружаются</p>
        </div>
        <button
          className="theme-button"
          onClick={theme}
          disabled={!api || busy}
          aria-label={
            preferences.theme === "light"
              ? "Включить тёмную тему"
              : "Включить светлую тему"
          }
        >
          {preferences.theme === "light" ? (
            <Moon size={17} />
          ) : (
            <Sun size={17} />
          )}
          <span>
            {preferences.theme === "light" ? "Тёмная тема" : "Светлая тема"}
          </span>
        </button>
      </aside>
      <div className="workspace">
        <header className="toolbar">
          <span>
            Compresso <ChevronRight size={13} />
            <b>
              {view === "queue"
                ? "Сжатие файлов"
                : view === "results"
                  ? "Результаты"
                  : "Приложение"}
            </b>
          </span>
          <span className="local-indicator">
            <i />
            Локальная обработка
          </span>
        </header>
        {error && (
          <div className="alert" role="alert">
            <span>{error}</span>
            <button aria-label="Закрыть сообщение" onClick={() => setError("")}>
              <X size={17} />
            </button>
          </div>
        )}
        {(received || incoming > 0) && (
          <div className="alert" role="status">
            <span>
              {incoming > 0 && active
                ? "Получен файл из FluxGrab. Добавим в очередь после текущей обработки."
                : "Файл из FluxGrab добавлен. Выберите настройки и нажмите «Сжать файлы»."}
            </span>
            <button
              aria-label="Скрыть уведомление о передаче"
              onClick={() => setReceived(false)}
            >
              <X size={17} />
            </button>
          </div>
        )}
        {loading ? (
          <div className="loading" role="status">
            <Loader2 className="spin" />
            Запускаем обработчик…
          </div>
        ) : (
          <div className={`content ${view === "queue" ? "with-settings" : ""}`}>
            <main>
              <div className="heading">
                <div>
                  <p className="eyebrow">
                    {view === "queue"
                      ? "ВИДЕО И ФОТО"
                      : view === "results"
                        ? "ГОТОВЫЕ ФАЙЛЫ"
                        : "НА ЭТОМ КОМПЬЮТЕРЕ"}
                  </p>
                  <h1>
                    {view === "queue"
                      ? "Сжатие файлов"
                      : view === "results"
                        ? "Ваши результаты"
                        : "Приложение"}
                  </h1>
                  <p>
                    {view === "queue"
                      ? "Выберите файлы. Настройте размер. Сохраните результат."
                      : view === "results"
                        ? "Итог последней обработки. Исходные файлы сохранены."
                        : "Обработчик и инструменты для локального сжатия."}
                  </p>
                </div>
                {view === "queue" && files.length > 0 && (
                  <button
                    className="subtle"
                    onClick={() => {
                      setFiles([]);
                      setChecked(new Set());
                    }}
                    disabled={active || busy}
                  >
                    <Trash2 size={15} />
                    Очистить очередь
                  </button>
                )}
              </div>
              {view === "queue" ? (
                <>
                  <div
                    className={`dropzone ${files.length ? "compact" : ""} ${dragging ? "dragging" : ""}`}
                    onDragOver={(e) => {
                      e.preventDefault();
                      if (!active) setDragging(true);
                    }}
                    onDragLeave={() => setDragging(false)}
                    onDrop={(e) => {
                      e.preventDefault();
                      setDragging(false);
                      void importFiles([...e.dataTransfer.files]);
                    }}
                  >
                    <div className="upload-symbol">
                      <UploadCloud
                        size={files.length ? 23 : 34}
                        strokeWidth={1.4}
                      />
                    </div>
                    <div>
                      <h2>
                        {files.length
                          ? "Добавить ещё файлы"
                          : "Перетащите файлы сюда"}
                      </h2>
                      <p>Видео, фото или HEIC · исходники не изменяются</p>
                    </div>
                    <div className="drop-actions">
                      <button
                        className="primary"
                        disabled={!api || active || busy}
                        onClick={() => choose()}
                      >
                        <Plus size={16} />
                        Добавить файлы
                      </button>
                      <button
                        disabled={!api || active || busy}
                        onClick={() => choose(true)}
                      >
                        <FolderOpen size={16} />
                        Папка с фото
                      </button>
                    </div>
                    <input
                      type="file"
                      ref={dropInput}
                      multiple
                      hidden
                      data-testid="drop-files"
                      onChange={(e) => {
                        void importFiles([...(e.target.files || [])]);
                        e.target.value = "";
                      }}
                    />
                  </div>
                  {files.length > 0 && (
                    <>
                      <div className="queue-tools">
                        <div
                          className="filter-tabs"
                          role="group"
                          aria-label="Тип файлов"
                        >
                          {[
                            ["all", "Все"],
                            ["video", "Видео"],
                            ["image", "Фото"],
                          ].map(([value, label]) => (
                            <button
                              key={value}
                              aria-pressed={mode === value}
                              onClick={() => setMode(value)}
                              disabled={active}
                            >
                              {label}
                            </button>
                          ))}
                        </div>
                        <span>
                          {selected.length} выбрано · {size(total)}
                        </span>
                      </div>
                      <div className="file-list">
                        {displayed.map((file) => {
                          const item = job?.items.find(
                            (item) => item.path === file.path,
                          );
                          const Icon =
                            file.kind === "video" ? FileVideo : FileImage;
                          return (
                            <article className="file-row" key={file.path}>
                              <input
                                aria-label={`Выбрать ${file.name}`}
                                type="checkbox"
                                checked={checked.has(file.path)}
                                disabled={active || busy}
                                onChange={(e) =>
                                  setChecked((old) => {
                                    const next = new Set(old);
                                    if (e.target.checked) next.add(file.path);
                                    else next.delete(file.path);
                                    return next;
                                  })
                                }
                              />
                              <span className={`file-icon ${file.kind}`}>
                                <Icon size={23} />
                              </span>
                              <div className="file-copy">
                                <h3 title={file.path}>{file.name}</h3>
                                <p>
                                  {size(file.size)} ·{" "}
                                  {file.kind === "video"
                                    ? "Видео"
                                    : "Фотография"}
                                </p>
                                {item?.error && (
                                  <p className="file-error">{item.error}</p>
                                )}
                                {item?.status === "running" && (
                                  <div className="mini-progress">
                                    <span
                                      style={{ width: `${item.progress}%` }}
                                    />
                                  </div>
                                )}
                              </div>
                              {item && (
                                <span className={`item-status ${item.status}`}>
                                  {item.status === "running"
                                    ? `${item.progress}%`
                                    : statusNames[item.status]}
                                </span>
                              )}
                              <button
                                className="icon-button"
                                aria-label={`Убрать ${file.name}`}
                                disabled={active || busy}
                                onClick={() => remove(file.path)}
                              >
                                <X size={16} />
                              </button>
                            </article>
                          );
                        })}
                      </div>
                    </>
                  )}
                  {missingTools && (
                    <div className="tool-warning">
                      Для выбранных файлов нужен FFmpeg с FFprobe в PATH.
                      Фотографии JPEG/PNG/WebP можно обрабатывать без него.
                    </div>
                  )}
                  <section className="destination">
                    <FolderOpen size={19} />
                    <div>
                      <strong>Папка результатов</strong>
                      <p title={preferences.output}>
                        {preferences.output || "Выберите папку"}
                      </p>
                    </div>
                    <button
                      disabled={active || busy || !api}
                      onClick={() =>
                        void action(async () => {
                          const output = await api!.pickOutput();
                          if (output)
                            setPreferences((old) => ({ ...old, output }));
                        })
                      }
                    >
                      Изменить
                    </button>
                  </section>
                  <div className="action-bar">
                    <div>
                      <strong>
                        {active
                          ? statusText()
                          : `${selected.length} файлов к обработке`}
                      </strong>
                      <p>
                        {active
                          ? "Готовые результаты останутся при остановке."
                          : "Результаты получат новые имена. Файлы не перезаписываются."}
                      </p>
                    </div>
                    {active ? (
                      <button
                        className="stop"
                        disabled={busy || job?.status === "cancelling"}
                        onClick={() =>
                          void action(async () => {
                            await api!.cancel();
                          })
                        }
                      >
                        <Square size={13} fill="currentColor" />
                        Остановить
                      </button>
                    ) : (
                      <button
                        className="primary start"
                        disabled={
                          busy ||
                          !api ||
                          !health ||
                          !selected.length ||
                          missingTools ||
                          !preferences.output
                        }
                        onClick={start}
                      >
                        {busy ? (
                          <Loader2 className="spin" size={16} />
                        ) : (
                          <Minimize2 size={17} />
                        )}
                        Сжать файлы
                      </button>
                    )}
                  </div>
                  {job && (
                    <section className="job-summary">
                      <div>
                        <span className={`status-pill ${job.status}`}>
                          {statusText()}
                        </span>
                        <button
                          className="link-button"
                          onClick={() => setView("results")}
                        >
                          Результаты <ArrowUpRight size={15} />
                        </button>
                        <button
                          className="link-button"
                          onClick={() => setLogs((v) => !v)}
                        >
                          <Terminal size={15} />
                          {logs ? "Скрыть журнал" : "Журнал"}
                        </button>
                      </div>
                      {active && (
                        <progress
                          aria-label="Общий прогресс"
                          max={100}
                          value={job.progress}
                        />
                      )}{" "}
                      {logs && (
                        <pre className="log" tabIndex={0}>
                          {job.logs.join("\n") || "Обработка без сообщений."}
                        </pre>
                      )}
                    </section>
                  )}
                </>
              ) : view === "results" ? (
                <>
                  {!job ? (
                    <div className="empty">
                      <History size={38} />
                      <h2>Результаты появятся здесь</h2>
                      <p>
                        Добавьте файлы на вкладке «Сжатие» и запустите
                        обработку.
                      </p>
                      <button
                        className="primary"
                        onClick={() => setView("queue")}
                      >
                        К сжатию
                      </button>
                    </div>
                  ) : (
                    <>
                      <div className="result-metrics">
                        <article>
                          <small>Обработано</small>
                          <strong>
                            {success.length}
                            <span> / {job.items.length}</span>
                          </strong>
                        </article>
                        <article>
                          <small>Было</small>
                          <strong>{size(before)}</strong>
                        </article>
                        <article>
                          <small>Стало</small>
                          <strong>{size(after)}</strong>
                        </article>
                        <article
                          className={after <= before ? "saving" : "growing"}
                        >
                          <small>
                            {after <= before
                              ? "Сэкономлено"
                              : "Размер увеличился"}
                          </small>
                          <strong>{size(Math.abs(before - after))}</strong>
                        </article>
                      </div>
                      <div className="result-header">
                        <h2>{statusText()}</h2>
                        <button
                          onClick={() =>
                            void action(async () => {
                              await api!.openOutput();
                            })
                          }
                          disabled={!success.length}
                        >
                          <FolderOpen size={16} />
                          Открыть папку
                        </button>
                      </div>
                      <div className="results-list">
                        {job.items.map((item) => (
                          <article className="result-row" key={item.path}>
                            <span className={`result-symbol ${item.status}`}>
                              {item.status === "success" ? (
                                <Check size={19} />
                              ) : item.status === "running" ? (
                                <Loader2 size={19} className="spin" />
                              ) : (
                                <X size={19} />
                              )}
                            </span>
                            <div>
                              <h3>{item.name}</h3>
                              <p>
                                {item.status === "success"
                                  ? `${size(item.before || 0)} → ${size(item.after || 0)}`
                                  : item.error || statusNames[item.status]}
                              </p>
                              {item.output && (
                                <small title={item.output}>
                                  {item.output.split(/[\\/]/).pop()}
                                </small>
                              )}
                            </div>
                            {item.status === "success" && (
                              <>
                                <span
                                  className={
                                    (item.saved_percent || 0) >= 0
                                      ? "size-change"
                                      : "size-change growing"
                                  }
                                >
                                  {(item.saved_percent || 0) >= 0 ? (
                                    <ArrowDownRight size={16} />
                                  ) : (
                                    <ArrowUpRight size={16} />
                                  )}{" "}
                                  {Math.abs(item.saved_percent || 0)}%
                                </span>
                                <button
                                  className="icon-button"
                                  aria-label={`Показать результат ${item.name}`}
                                  onClick={() =>
                                    void action(async () => {
                                      await api!.reveal(item.output!);
                                    })
                                  }
                                >
                                  <FolderOpen size={17} />
                                </button>
                              </>
                            )}
                          </article>
                        ))}
                      </div>
                      <details className="result-log">
                        <summary>Журнал обработки</summary>
                        <pre className="log" tabIndex={0}>
                          {job.logs.join("\n") ||
                            "Нет дополнительных сообщений."}
                        </pre>
                      </details>
                    </>
                  )}
                </>
              ) : (
                <>
                  <div className="info-card">
                    <ShieldCheck size={25} />
                    <div>
                      <h2>Файлы обрабатываются локально</h2>
                      <p>
                        В приложении нет отправки файлов в облако. Результаты
                        сохраняются отдельно от оригиналов.
                      </p>
                    </div>
                  </div>
                  <section className="tool-list">
                    <h2>Инструменты</h2>
                    {[
                      [
                        "Python-обработчик",
                        health
                          ? health.bundled
                            ? "Встроен в приложение"
                            : "Окружение разработки"
                          : "Не запущен",
                        !!health,
                      ],
                      ["Pillow", health?.pillow || "Недоступен", !!health],
                      [
                        "FFmpeg",
                        health?.ffmpeg ? "Доступен" : "Не найден в PATH",
                        !!health?.ffmpeg,
                      ],
                      [
                        "FFprobe",
                        health?.ffprobe ? "Доступен" : "Не найден в PATH",
                        !!health?.ffprobe,
                      ],
                    ].map(([name, detail, ok]) => (
                      <div className="tool-row" key={String(name)}>
                        <span>{name}</span>
                        <strong className={ok ? "available" : "unavailable"}>
                          {detail}
                        </strong>
                      </div>
                    ))}
                  </section>
                  <p className="tools-help">
                    Для видео и HEIC нужен системный FFmpeg. После установки
                    добавьте папку bin в PATH и перезапустите Compresso. Python
                    отдельно устанавливать для готовой сборки не нужно.
                  </p>
                  <button
                    disabled={busy}
                    onClick={() =>
                      void action(async () => {
                        await boot();
                      })
                    }
                  >
                    <Settings2 size={16} />
                    Проверить инструменты
                  </button>
                </>
              )}
            </main>
            {view === "queue" && (
              <Settings
                video={video}
                image={image}
                setVideo={setVideo}
                setImage={setImage}
                disabled={active || busy}
                tab={tab}
                setTab={setTab}
              />
            )}
          </div>
        )}
        <footer>
          <span>
            <i />
            {statusText()}
          </span>
          <span>Compresso · всё локально</span>
        </footer>
      </div>
    </div>
  );
}
