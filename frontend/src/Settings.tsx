import {
  ChevronDown,
  SlidersHorizontal,
  Zap,
  Scale,
  Minimize2,
} from "lucide-react";
import type { ImageSettings, VideoSettings } from "./types";
const modes = [
  { id: "fast", name: "Быстро", detail: "Для отправки и просмотра", icon: Zap },
  { id: "balanced", name: "Баланс", detail: "Качество и размер", icon: Scale },
  {
    id: "small",
    name: "Компактно",
    detail: "H.265 · обработка дольше",
    icon: Minimize2,
  },
  {
    id: "custom",
    name: "Свои параметры",
    detail: "Настроить всё вручную",
    icon: SlidersHorizontal,
  },
] as const;
export function Settings({
  video,
  image,
  setVideo,
  setImage,
  disabled,
  tab,
  setTab,
}: {
  video: VideoSettings;
  image: ImageSettings;
  setVideo: (next: VideoSettings) => void;
  setImage: (next: ImageSettings) => void;
  disabled: boolean;
  tab: string;
  setTab: (value: string) => void;
}) {
  return (
    <aside className="settings-panel" aria-label="Параметры сжатия">
      <div className="panel-title">
        <span>Параметры</span>
        <SlidersHorizontal size={17} />
      </div>
      <div className="segmented" role="group" aria-label="Параметры для">
        <button aria-pressed={tab === "video"} onClick={() => setTab("video")}>
          Видео
        </button>
        <button aria-pressed={tab === "image"} onClick={() => setTab("image")}>
          Фото
        </button>
      </div>
      <fieldset disabled={disabled}>
        {tab === "video" ? (
          <>
            <h3>Режим сжатия</h3>
            <div className="preset-list">
              {modes.map((mode) => (
                <button
                  key={mode.id}
                  type="button"
                  className={
                    video.mode === mode.id ? "preset selected" : "preset"
                  }
                  aria-pressed={video.mode === mode.id}
                  onClick={() => setVideo({ ...video, mode: mode.id })}
                >
                  <mode.icon size={18} />
                  <span>
                    <strong>{mode.name}</strong>
                    <small>{mode.detail}</small>
                  </span>
                  <span className="radio-dot" />
                </button>
              ))}
            </div>
            <h3>Размер результата</h3>
            <label>
              Лимит размера
              <select
                aria-label="Лимит размера"
                value={
                  [0, 2048, 50, 25].includes(video.limit_mb)
                    ? video.limit_mb
                    : "custom"
                }
                onChange={(e) =>
                  setVideo({
                    ...video,
                    limit_mb:
                      e.target.value === "custom"
                        ? 100
                        : Number(e.target.value),
                  })
                }
              >
                <option value={0}>По качеству · без лимита</option>
                <option value={2048}>До 2 ГБ</option>
                <option value={50}>До 50 МБ</option>
                <option value={25}>До 25 МБ</option>
                <option value="custom">Свой лимит</option>
              </select>
            </label>
            {![0, 2048, 50, 25].includes(video.limit_mb) && (
              <label>
                Лимит, МБ
                <input
                  aria-label="Свой лимит, МБ"
                  type="number"
                  min={1}
                  max={102400}
                  value={video.limit_mb}
                  onChange={(e) =>
                    setVideo({ ...video, limit_mb: Number(e.target.value) })
                  }
                />
              </label>
            )}
            {!!video.limit_mb && (
              <p className="hint">
                Два прохода занимают больше времени. Слишком маленький лимит
                потребует уменьшить разрешение или убрать звук.
              </p>
            )}
            <label className="switch-label">
              <input
                type="checkbox"
                checked={video.keep_audio}
                onChange={(e) =>
                  setVideo({ ...video, keep_audio: e.target.checked })
                }
              />
              Сохранить звук
            </label>
            {video.mode === "custom" && (
              <details open>
                <summary>
                  Ручные настройки <ChevronDown size={15} />
                </summary>
                <div className="advanced">
                  <div className="field-pair">
                    <label>
                      Кодек
                      <select
                        value={video.codec}
                        onChange={(e) =>
                          setVideo({
                            ...video,
                            codec: e.target.value as VideoSettings["codec"],
                          })
                        }
                      >
                        <option>H.264</option>
                        <option>H.265</option>
                      </select>
                    </label>
                    <label>
                      Разрешение
                      <select
                        value={video.resolution}
                        onChange={(e) =>
                          setVideo({ ...video, resolution: e.target.value })
                        }
                      >
                        {["original", "2160p", "1080p", "720p", "480p"].map(
                          (value) => (
                            <option key={value} value={value}>
                              {value === "original" ? "Оригинал" : value}
                            </option>
                          ),
                        )}
                      </select>
                    </label>
                  </div>
                  <label>
                    Скорость кодирования
                    <select
                      value={video.preset}
                      onChange={(e) =>
                        setVideo({ ...video, preset: e.target.value })
                      }
                    >
                      {[
                        "ultrafast",
                        "superfast",
                        "veryfast",
                        "faster",
                        "fast",
                        "medium",
                        "slow",
                        "slower",
                        "veryslow",
                      ].map((value) => (
                        <option key={value}>{value}</option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Качество CRF <output>{video.crf}</output>
                    <input
                      aria-label="Качество CRF"
                      type="range"
                      min={0}
                      max={51}
                      value={video.crf}
                      onChange={(e) =>
                        setVideo({ ...video, crf: Number(e.target.value) })
                      }
                    />
                  </label>
                  <p className="hint">
                    Меньше CRF — выше качество и больше файл. При лимите
                    используется рассчитанный битрейт.
                  </p>
                </div>
              </details>
            )}
          </>
        ) : (
          <>
            <h3>Качество фотографий</h3>
            <label>
              Качество <output>{image.quality}%</output>
              <input
                aria-label="Качество фото"
                type="range"
                min={1}
                max={100}
                value={image.quality}
                onChange={(e) =>
                  setImage({ ...image, quality: Number(e.target.value) })
                }
              />
            </label>
            <p className="hint">
              Для JPEG и WebP. PNG сжимается без потери качества.
            </p>
            <h3>Размер изображения</h3>
            <label>
              Длинная сторона
              <select
                aria-label="Длинная сторона"
                value={image.max_dimension}
                onChange={(e) =>
                  setImage({ ...image, max_dimension: Number(e.target.value) })
                }
              >
                {[0, 3840, 2560, 1920, 1280, 800].map((value) => (
                  <option key={value} value={value}>
                    {value ? `${value} px` : "Оригинал"}
                  </option>
                ))}
              </select>
            </label>
            <p className="hint">
              Пропорции сохраняются. Маленькие фотографии не увеличиваются.
            </p>
            <h3>Формат и данные</h3>
            <label className="switch-label">
              <input
                type="checkbox"
                checked={image.convert_to_jpg}
                onChange={(e) =>
                  setImage({ ...image, convert_to_jpg: e.target.checked })
                }
              />
              Конвертировать в JPEG
            </label>
            <p className="hint">
              Прозрачный фон станет белым. HEIC/HEIF конвертируются через
              FFmpeg.
            </p>
            <label className="switch-label">
              <input
                type="checkbox"
                checked={image.keep_metadata}
                onChange={(e) =>
                  setImage({ ...image, keep_metadata: e.target.checked })
                }
              />
              Сохранить EXIF
            </label>
            <p className="hint">
              EXIF может содержать геопозицию и данные камеры. По умолчанию он
              удаляется.
            </p>
          </>
        )}
      </fieldset>
      <div className="panel-note">
        <span />
        Исходные файлы остаются без изменений
      </div>
    </aside>
  );
}
