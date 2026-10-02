"""
Compresso - local desktop app for video compression and batch photo optimization.

How to install:
1. Install Python 3.10 or newer.
2. Install FFmpeg and add it to PATH.
   Windows:
   - Download FFmpeg from https://ffmpeg.org/download.html
     or https://www.gyan.dev/ffmpeg/builds/
   - Extract the archive.
   - Add the `bin` folder with `ffmpeg.exe` and `ffprobe.exe` to PATH.
3. Install Python dependencies:
   pip install PyQt6 Pillow
4. Run the app:
   python video_compressor.py

Notes:
- Video compression uses system FFmpeg via subprocess.
- Image compression uses Pillow for JPG/PNG/WebP and FFmpeg fallback for HEIC/HEIF.
- Everything is processed locally on your computer.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
from desktop_theme import apply_theme
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

from PIL import Image, ImageOps, UnidentifiedImageError
from PyQt6.QtCore import QThread, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QAction, QDesktopServices, QDragEnterEvent, QDropEvent
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QProgressBar,
    QRadioButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)


VIDEO_EXTENSIONS = {
    ".mp4",
    ".mkv",
    ".mov",
    ".avi",
    ".wmv",
    ".flv",
    ".webm",
    ".m4v",
    ".ts",
    ".mpeg",
    ".mpg",
}
IMAGE_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".bmp",
    ".tif",
    ".tiff",
    ".heic",
    ".heif",
}
HEIC_EXTENSIONS = {".heic", ".heif"}
DURATION_RE = re.compile(r"Duration:\s*(\d{2}:\d{2}:\d{2}\.\d+)")
TIME_RE = re.compile(r"time=(\d{2}:\d{2}:\d{2}\.\d+)")


def hhmmss_to_seconds(value: str) -> float:
    hours, minutes, seconds = value.split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def human_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"

    units = ["KB", "MB", "GB", "TB"]
    size = float(size_bytes)
    for unit in units:
        size /= 1024
        if size < 1024 or unit == units[-1]:
            return f"{size:.1f} {unit}"
    return f"{size_bytes} B"


def build_output_filename(path: Path, suffix: str, extension: Optional[str] = None) -> str:
    ext = extension or path.suffix
    return f"{path.stem}{suffix}{ext}"


def is_video_file(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS


def is_image_file(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS


def iter_supported_images(folder: Path) -> Iterable[Path]:
    for item in sorted(folder.iterdir()):
        if item.is_file() and item.suffix.lower() in IMAGE_EXTENSIONS:
            yield item


@dataclass(slots=True)
class VideoSettings:
    mode_name: str
    codec: str
    preset: str
    resolution: str
    keep_audio: bool
    crf: int
    target_mode: str
    target_limit_mb: int


@dataclass(slots=True)
class ImageSettings:
    quality: int
    max_dimension: int
    convert_to_jpg: bool
    keep_metadata: bool


class MediaWorker(QThread):
    progress_changed = pyqtSignal(int)
    log_message = pyqtSignal(str)
    finished_success = pyqtSignal(str)
    failed = pyqtSignal(str)
    state_changed = pyqtSignal(bool)

    def __init__(
        self,
        input_path: Path,
        output_dir: Path,
        video_settings: VideoSettings,
        image_settings: ImageSettings,
    ) -> None:
        super().__init__()
        self.input_path = input_path
        self.output_dir = output_dir
        self.video_settings = video_settings
        self.image_settings = image_settings
        self._process: Optional[subprocess.Popen[str]] = None
        self._cancel_requested = False

    def cancel(self) -> None:
        self._cancel_requested = True
        process = self._process
        if process and process.poll() is None:
            try:
                process.terminate()
            except OSError:
                pass

    def run(self) -> None:
        self.state_changed.emit(True)
        self._cancel_requested = False

        try:
            self.output_dir.mkdir(parents=True, exist_ok=True)

            if is_video_file(self.input_path):
                summary = self._process_video(self.input_path)
            elif is_image_file(self.input_path):
                summary = self._process_images([self.input_path])
            elif self.input_path.is_dir():
                images = list(iter_supported_images(self.input_path))
                if not images:
                    raise ValueError("В выбранной папке не найдено поддерживаемых изображений.")
                summary = self._process_images(images)
            else:
                raise ValueError("Поддерживаются видеофайлы, изображения или папка с изображениями.")
        except Exception as exc:  # noqa: BLE001
            self.state_changed.emit(False)
            self.failed.emit(str(exc))
            return

        self.state_changed.emit(False)
        if self._cancel_requested:
            self.progress_changed.emit(0)
            self.failed.emit("Обработка отменена пользователем.")
            return

        self.progress_changed.emit(100)
        self.finished_success.emit(summary)

    def _process_video(self, input_path: Path) -> str:
        duration = self._probe_duration(input_path)
        if duration <= 0:
            raise ValueError("Не удалось определить длительность видео через ffprobe.")

        output_path = self.output_dir / build_output_filename(input_path.with_suffix(".mp4"), "_compressed")
        command = self._build_video_command(input_path, output_path, duration)
        self.log_message.emit("Обработка видео через FFmpeg:")
        self.log_message.emit(self._format_command(command))
        self._run_ffmpeg_command(command, duration, output_path)

        original_size = input_path.stat().st_size
        compressed_size = output_path.stat().st_size
        return (
            "Готово.\n"
            f"Результат: {output_path}\n"
            f"Было: {human_size(original_size)}\n"
            f"Стало: {human_size(compressed_size)}"
        )

    def _build_video_command(self, input_path: Path, output_path: Path, duration: float) -> list[str]:
        codec_map = {"H.264": "libx264", "H.265": "libx265"}
        codec = codec_map[self.video_settings.codec]
        command = [
            "ffmpeg",
            "-y",
            "-i",
            str(input_path),
            "-c:v",
            codec,
            "-preset",
            self.video_settings.preset,
            "-movflags",
            "+faststart",
        ]

        if self.video_settings.resolution != "Оригинал":
            height = self.video_settings.resolution.replace("p", "")
            command.extend(["-vf", f"scale=-2:{height}"])

        if self.video_settings.target_mode == "По CRF":
            command.extend(["-crf", str(self.video_settings.crf)])
        else:
            bitrate_kbps = self._calculate_target_bitrate(duration)
            if bitrate_kbps <= 0:
                raise ValueError("Не удалось рассчитать битрейт для заданного лимита.")
            command.extend(
                [
                    "-b:v",
                    f"{bitrate_kbps}k",
                    "-maxrate",
                    f"{max(bitrate_kbps, 300)}k",
                    "-bufsize",
                    f"{max(bitrate_kbps * 2, 600)}k",
                ]
            )

        if self.video_settings.keep_audio:
            audio_bitrate = 128
            if self.video_settings.target_mode != "По CRF":
                audio_bitrate = 96 if self.video_settings.target_limit_mb <= 50 else 128
            command.extend(["-c:a", "aac", "-b:a", f"{audio_bitrate}k"])
        else:
            command.append("-an")

        command.append(str(output_path))
        return command

    def _calculate_target_bitrate(self, duration: float) -> int:
        target_bytes = self.video_settings.target_limit_mb * 1024 * 1024
        audio_bitrate = 128000 if self.video_settings.keep_audio else 0
        container_overhead = 0.98
        total_bitrate = (target_bytes * 8 * container_overhead) / duration
        video_bitrate = total_bitrate - audio_bitrate
        return max(250, int(video_bitrate / 1000))

    def _probe_duration(self, input_path: Path) -> float:
        ffprobe_path = shutil.which("ffprobe")
        if not ffprobe_path:
            raise ValueError("ffprobe не найден в PATH. Установите полный пакет FFmpeg.")

        command = [
            ffprobe_path,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            str(input_path),
        ]
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if result.returncode != 0:
            raise ValueError(f"ffprobe завершился с ошибкой: {result.stderr.strip() or result.stdout.strip()}")

        payload = json.loads(result.stdout or "{}")
        duration_text = payload.get("format", {}).get("duration")
        try:
            return float(duration_text)
        except (TypeError, ValueError):
            return 0.0

    def _run_ffmpeg_command(self, command: list[str], duration: float, output_path: Path) -> None:
        try:
            self._process = subprocess.Popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
        except FileNotFoundError as exc:
            raise ValueError("FFmpeg не найден в PATH.") from exc

        assert self._process.stderr is not None

        for raw_line in self._process.stderr:
            if self._cancel_requested:
                break

            line = raw_line.rstrip()
            if line:
                self.log_message.emit(line)

            time_match = TIME_RE.search(line)
            if time_match and duration > 0:
                current_seconds = hhmmss_to_seconds(time_match.group(1))
                percent = max(0, min(100, int(current_seconds / duration * 100)))
                self.progress_changed.emit(percent)

        return_code = self._process.wait()
        self._process = None

        if self._cancel_requested:
            if output_path.exists():
                try:
                    output_path.unlink()
                except OSError:
                    pass
            return

        if return_code != 0 or not output_path.exists():
            if output_path.exists():
                try:
                    output_path.unlink()
                except OSError:
                    pass
            raise ValueError(f"FFmpeg завершился с кодом ошибки {return_code}. Проверьте лог.")

    def _process_images(self, images: list[Path]) -> str:
        converted = 0
        total_before = 0
        total_after = 0

        for index, image_path in enumerate(images, start=1):
            if self._cancel_requested:
                break

            self.log_message.emit(f"[{index}/{len(images)}] Обработка: {image_path.name}")
            output_path, before_size, after_size, was_converted = self._compress_single_image(image_path)
            converted += int(was_converted)
            total_before += before_size
            total_after += after_size
            self.log_message.emit(f"Сохранено: {output_path.name} ({human_size(before_size)} -> {human_size(after_size)})")
            self.progress_changed.emit(int(index / len(images) * 100))

        if self._cancel_requested:
            return "Обработка прервана."

        return (
            "Готово.\n"
            f"Файлов обработано: {len(images)}\n"
            f"Конвертировано в JPG: {converted}\n"
            f"Было: {human_size(total_before)}\n"
            f"Стало: {human_size(total_after)}"
        )

    def _compress_single_image(self, image_path: Path) -> tuple[Path, int, int, bool]:
        before_size = image_path.stat().st_size
        if image_path.suffix.lower() in HEIC_EXTENSIONS:
            output_path = self.output_dir / build_output_filename(image_path, "_compressed", ".jpg")
            self._convert_heic_with_ffmpeg(image_path, output_path)
            return output_path, before_size, output_path.stat().st_size, True

        target_extension = ".jpg" if self.image_settings.convert_to_jpg else image_path.suffix.lower()
        if target_extension not in {".jpg", ".jpeg", ".png", ".webp"}:
            target_extension = ".jpg"

        output_path = self.output_dir / build_output_filename(image_path, "_compressed", target_extension)

        try:
            with Image.open(image_path) as opened_image:
                image = ImageOps.exif_transpose(opened_image)
                image = image.convert("RGB") if target_extension in {".jpg", ".jpeg"} else image.copy()
                image = self._resize_image(image)

                save_kwargs: dict[str, object] = {"optimize": True}
                if target_extension in {".jpg", ".jpeg"}:
                    save_kwargs["quality"] = self.image_settings.quality
                    save_kwargs["progressive"] = True
                elif target_extension == ".webp":
                    save_kwargs["quality"] = self.image_settings.quality
                    save_kwargs["method"] = 6
                elif target_extension == ".png":
                    save_kwargs["compress_level"] = 9

                if self.image_settings.keep_metadata and "exif" in opened_image.info:
                    save_kwargs["exif"] = opened_image.info["exif"]

                image.save(output_path, **save_kwargs)
        except UnidentifiedImageError as exc:
            raise ValueError(f"Файл {image_path.name} не удалось распознать как изображение.") from exc

        return output_path, before_size, output_path.stat().st_size, target_extension in {".jpg", ".jpeg"}

    def _resize_image(self, image: Image.Image) -> Image.Image:
        max_dimension = self.image_settings.max_dimension
        if max_dimension <= 0:
            return image

        width, height = image.size
        larger_side = max(width, height)
        if larger_side <= max_dimension:
            return image

        ratio = max_dimension / larger_side
        new_size = (max(1, int(width * ratio)), max(1, int(height * ratio)))
        return image.resize(new_size, Image.Resampling.LANCZOS)

    def _convert_heic_with_ffmpeg(self, input_path: Path, output_path: Path) -> None:
        command = [
            "ffmpeg",
            "-y",
            "-i",
            str(input_path),
            "-frames:v",
            "1",
            "-q:v",
            str(max(2, min(31, math.floor((100 - self.image_settings.quality) / 3) + 2))),
            str(output_path),
        ]
        self.log_message.emit("HEIC конвертируется через FFmpeg:")
        self.log_message.emit(self._format_command(command))

        try:
            result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
        except FileNotFoundError as exc:
            raise ValueError("FFmpeg не найден в PATH.") from exc

        if result.stderr.strip():
            self.log_message.emit(result.stderr.strip())

        if result.returncode != 0 or not output_path.exists():
            raise ValueError(f"Не удалось конвертировать {input_path.name} из HEIC/HEIF.")

    @staticmethod
    def _format_command(command: list[str]) -> str:
        return " ".join(f'"{part}"' if " " in part else part for part in command)


class DropFrame(QFrame):
    path_dropped = pyqtSignal(object)

    def __init__(self) -> None:
        super().__init__()
        self.setAcceptDrops(True)
        self.setObjectName("dropFrame")

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        urls = event.mimeData().urls()
        if urls and any(url.isLocalFile() for url in urls):
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        urls = event.mimeData().urls()
        if not urls:
            event.ignore()
            return

        first_local = next((Path(url.toLocalFile()) for url in urls if url.isLocalFile()), None)
        if first_local is None:
            event.ignore()
            return

        self.path_dropped.emit(first_local)
        event.acceptProposedAction()


class MainWindow(QMainWindow):
    MODE_PRESETS = {
        "Быстро / Низкое качество": {"codec": "H.264", "preset": "ultrafast", "resolution": "720p", "crf": 31},
        "Баланс": {"codec": "H.264", "preset": "medium", "resolution": "1080p", "crf": 24},
        "Максимальное сжатие": {"codec": "H.265", "preset": "slow", "resolution": "720p", "crf": 28},
    }
    TARGET_LIMITS = {
        "По CRF": 0,
        "Telegram 2 GB": 2048,
        "Discord 50 MB": 50,
        "Discord 25 MB": 25,
    }

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Compresso")
        self.resize(980, 860)

        self.worker: Optional[MediaWorker] = None
        self.selected_path: Optional[Path] = None
        self.last_output_dir: Optional[Path] = None
        self.default_output_dir = (Path.cwd() / "compressed").resolve()

        self._build_ui()
        self._apply_styles()
        self._connect_signals()
        self._update_ui_mode()
        self.output_dir_edit.setText(str(self.default_output_dir))

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(14)

        title = QLabel("Compresso")
        title.setObjectName("titleLabel")
        subtitle = QLabel(
            "Локальное сжатие видео, пачек фото и конвертация HEIC в JPG без онлайн-сервисов."
        )
        subtitle.setObjectName("subtitleLabel")
        root.addWidget(title)
        root.addWidget(subtitle)

        self.drop_frame = DropFrame()
        drop_layout = QVBoxLayout(self.drop_frame)
        drop_layout.setContentsMargins(18, 18, 18, 18)
        drop_layout.setSpacing(10)

        drop_hint = QLabel("Перетащите сюда видеофайл, фото или папку с изображениями")
        drop_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        drop_hint.setObjectName("dropHint")

        self.path_edit = QLineEdit()
        self.path_edit.setReadOnly(True)
        self.path_edit.setPlaceholderText("Файл или папка пока не выбраны")

        chooser_row = QHBoxLayout()
        self.select_file_button = QPushButton("Выбрать файл")
        self.select_folder_button = QPushButton("Выбрать папку")
        chooser_row.addWidget(self.select_file_button)
        chooser_row.addWidget(self.select_folder_button)

        drop_layout.addWidget(drop_hint)
        drop_layout.addWidget(self.path_edit)
        drop_layout.addLayout(chooser_row)
        root.addWidget(self.drop_frame)

        mode_group = QGroupBox("Сценарий обработки")
        mode_layout = QHBoxLayout(mode_group)
        self.auto_mode_radio = QRadioButton("Автоопределение")
        self.video_mode_radio = QRadioButton("Только видео")
        self.image_mode_radio = QRadioButton("Только фото")
        self.auto_mode_radio.setChecked(True)
        for radio in (self.auto_mode_radio, self.video_mode_radio, self.image_mode_radio):
            mode_layout.addWidget(radio)
        root.addWidget(mode_group)

        video_group = QGroupBox("Настройки видео")
        video_layout = QFormLayout(video_group)
        self.fast_radio = QRadioButton("Быстро / Низкое качество")
        self.balance_radio = QRadioButton("Баланс")
        self.max_radio = QRadioButton("Максимальное сжатие")
        self.custom_radio = QRadioButton("Свои параметры")
        self.balance_radio.setChecked(True)

        mode_box = QWidget()
        mode_box_layout = QVBoxLayout(mode_box)
        mode_box_layout.setContentsMargins(0, 0, 0, 0)
        for radio in (self.fast_radio, self.balance_radio, self.max_radio, self.custom_radio):
            mode_box_layout.addWidget(radio)

        self.video_target_combo = QComboBox()
        self.video_target_combo.addItems(
            ["По CRF", "Telegram 2 GB", "Discord 50 MB", "Discord 25 MB", "Свой лимит"]
        )
        self.custom_limit_spin = QSpinBox()
        self.custom_limit_spin.setRange(1, 50000)
        self.custom_limit_spin.setSuffix(" MB")
        self.custom_limit_spin.setValue(100)

        self.custom_video_group = QGroupBox("Ручные параметры видео")
        custom_video_form = QFormLayout(self.custom_video_group)

        self.crf_slider = QSlider(Qt.Orientation.Horizontal)
        self.crf_slider.setRange(0, 51)
        self.crf_slider.setValue(23)
        self.crf_label = QLabel("23")
        crf_box = QWidget()
        crf_layout = QHBoxLayout(crf_box)
        crf_layout.setContentsMargins(0, 0, 0, 0)
        crf_layout.addWidget(self.crf_slider)
        crf_layout.addWidget(self.crf_label)

        self.codec_combo = QComboBox()
        self.codec_combo.addItems(["H.264", "H.265"])
        self.resolution_combo = QComboBox()
        self.resolution_combo.addItems(["Оригинал", "1080p", "720p", "480p"])
        self.preset_combo = QComboBox()
        self.preset_combo.addItems(["ultrafast", "fast", "medium", "slow"])
        self.preset_combo.setCurrentText("medium")
        self.keep_audio_checkbox = QCheckBox("Сохранить аудио")
        self.keep_audio_checkbox.setChecked(True)

        custom_video_form.addRow("CRF:", crf_box)
        custom_video_form.addRow("Кодек:", self.codec_combo)
        custom_video_form.addRow("Разрешение:", self.resolution_combo)
        custom_video_form.addRow("Пресет:", self.preset_combo)
        custom_video_form.addRow("", self.keep_audio_checkbox)

        target_box = QWidget()
        target_box_layout = QHBoxLayout(target_box)
        target_box_layout.setContentsMargins(0, 0, 0, 0)
        target_box_layout.addWidget(self.video_target_combo)
        target_box_layout.addWidget(self.custom_limit_spin)

        video_layout.addRow("Режим:", mode_box)
        video_layout.addRow("Цель по размеру:", target_box)
        video_layout.addRow("", self.custom_video_group)
        root.addWidget(video_group)

        image_group = QGroupBox("Настройки фото")
        image_layout = QFormLayout(image_group)
        self.image_quality_slider = QSlider(Qt.Orientation.Horizontal)
        self.image_quality_slider.setRange(20, 100)
        self.image_quality_slider.setValue(82)
        self.image_quality_label = QLabel("82")
        quality_box = QWidget()
        quality_layout = QHBoxLayout(quality_box)
        quality_layout.setContentsMargins(0, 0, 0, 0)
        quality_layout.addWidget(self.image_quality_slider)
        quality_layout.addWidget(self.image_quality_label)

        self.max_dimension_combo = QComboBox()
        self.max_dimension_combo.addItems(["Оригинал", "2560", "1920", "1280", "1080"])
        self.convert_to_jpg_checkbox = QCheckBox("Конвертировать всё в JPG")
        self.convert_to_jpg_checkbox.setChecked(True)
        self.keep_metadata_checkbox = QCheckBox("Сохранять EXIF-метаданные")

        image_layout.addRow("Качество:", quality_box)
        image_layout.addRow("Макс. размер:", self.max_dimension_combo)
        image_layout.addRow("", self.convert_to_jpg_checkbox)
        image_layout.addRow("", self.keep_metadata_checkbox)
        root.addWidget(image_group)

        output_group = QGroupBox("Выходная папка")
        output_layout = QGridLayout(output_group)
        self.output_dir_edit = QLineEdit()
        self.output_dir_button = QPushButton("Выбрать папку")
        self.open_result_button = QPushButton("Открыть папку результата")
        self.open_result_button.setEnabled(False)
        output_layout.addWidget(self.output_dir_edit, 0, 0)
        output_layout.addWidget(self.output_dir_button, 0, 1)
        output_layout.addWidget(self.open_result_button, 1, 0, 1, 2)
        root.addWidget(output_group)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        root.addWidget(self.progress_bar)

        control_row = QHBoxLayout()
        self.start_button = QPushButton("Старт")
        self.stop_button = QPushButton("Стоп / Отмена")
        self.stop_button.setEnabled(False)
        control_row.addWidget(self.start_button)
        control_row.addWidget(self.stop_button)
        root.addLayout(control_row)

        self.log_output = QPlainTextEdit()
        self.log_output.setReadOnly(True)
        self.log_output.setPlaceholderText("Здесь появится лог FFmpeg и ход обработки...")
        root.addWidget(self.log_output, stretch=1)

        exit_action = QAction("Выход", self)
        exit_action.triggered.connect(self.close)
        self.menuBar().addAction(exit_action)

    def _apply_styles(self) -> None:
        self.setStyleSheet(
            """
            QWidget {
                background: #f6f5ef;
                color: #1c2430;
                font-size: 13px;
            }
            QMainWindow {
                background: #f6f5ef;
            }
            QGroupBox {
                border: 1px solid #d8d0c3;
                border-radius: 16px;
                margin-top: 14px;
                padding: 14px;
                background: #fffdf8;
                font-weight: 600;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 12px;
                padding: 0 6px;
            }
            QLineEdit, QComboBox, QPlainTextEdit, QSpinBox {
                border: 1px solid #c9c0b5;
                border-radius: 10px;
                padding: 8px 10px;
                background: #ffffff;
            }
            QPushButton {
                background: #bd4f2c;
                color: white;
                border: none;
                border-radius: 10px;
                padding: 10px 16px;
                font-weight: 600;
            }
            QPushButton:hover {
                background: #9d3f20;
            }
            QPushButton:disabled {
                background: #a8a29e;
            }
            QProgressBar {
                border: 1px solid #c9c0b5;
                border-radius: 10px;
                text-align: center;
                background: #ffffff;
                min-height: 22px;
            }
            QProgressBar::chunk {
                background: #2f6f5e;
                border-radius: 9px;
            }
            #titleLabel {
                font-size: 28px;
                font-weight: 700;
            }
            #subtitleLabel {
                color: #5f6772;
                margin-bottom: 6px;
            }
            #dropFrame {
                border: 2px dashed #b19b84;
                border-radius: 18px;
                background: #f2ebe1;
            }
            #dropHint {
                font-size: 16px;
                font-weight: 600;
                color: #26313f;
            }
            """
        )

    def _connect_signals(self) -> None:
        self.select_file_button.clicked.connect(self.select_input_file)
        self.select_folder_button.clicked.connect(self.select_input_folder)
        self.output_dir_button.clicked.connect(self.select_output_dir)
        self.start_button.clicked.connect(self.start_processing)
        self.stop_button.clicked.connect(self.cancel_processing)
        self.open_result_button.clicked.connect(self.open_result_folder)
        self.drop_frame.path_dropped.connect(self.handle_selected_path)

        self.crf_slider.valueChanged.connect(lambda value: self.crf_label.setText(str(value)))
        self.image_quality_slider.valueChanged.connect(
            lambda value: self.image_quality_label.setText(str(value))
        )
        self.video_target_combo.currentTextChanged.connect(self._update_ui_mode)

        for radio in (
            self.fast_radio,
            self.balance_radio,
            self.max_radio,
            self.custom_radio,
            self.auto_mode_radio,
            self.video_mode_radio,
            self.image_mode_radio,
        ):
            radio.toggled.connect(self._update_ui_mode)

    def _append_log(self, message: str) -> None:
        self.log_output.appendPlainText(message)
        scrollbar = self.log_output.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def _update_ui_mode(self) -> None:
        self.custom_video_group.setVisible(self.custom_radio.isChecked())
        self.custom_limit_spin.setVisible(self.video_target_combo.currentText() == "Свой лимит")
        force_image = self.image_mode_radio.isChecked()
        force_video = self.video_mode_radio.isChecked()
        self.custom_video_group.setEnabled(not force_image)
        self.video_target_combo.setEnabled(not force_image)
        self.custom_limit_spin.setEnabled(not force_image)
        self.keep_audio_checkbox.setEnabled(not force_image)
        self.codec_combo.setEnabled(not force_image and self.custom_radio.isChecked())
        self.resolution_combo.setEnabled(not force_image and self.custom_radio.isChecked())
        self.preset_combo.setEnabled(not force_image and self.custom_radio.isChecked())
        self.crf_slider.setEnabled(not force_image and self.custom_radio.isChecked())
        self.fast_radio.setEnabled(not force_image)
        self.balance_radio.setEnabled(not force_image)
        self.max_radio.setEnabled(not force_image)
        self.custom_radio.setEnabled(not force_image)
        self.image_quality_slider.setEnabled(not force_video)
        self.max_dimension_combo.setEnabled(not force_video)
        self.convert_to_jpg_checkbox.setEnabled(not force_video)
        self.keep_metadata_checkbox.setEnabled(not force_video)

    def _selected_processing_type(self, path: Path) -> str:
        if self.video_mode_radio.isChecked():
            return "video"
        if self.image_mode_radio.isChecked():
            return "images"
        if is_video_file(path):
            return "video"
        if is_image_file(path) or path.is_dir():
            return "images"
        return "unknown"

    def _selected_video_mode_name(self) -> str:
        if self.fast_radio.isChecked():
            return self.fast_radio.text()
        if self.max_radio.isChecked():
            return self.max_radio.text()
        if self.custom_radio.isChecked():
            return self.custom_radio.text()
        return self.balance_radio.text()

    def _collect_video_settings(self) -> VideoSettings:
        mode_name = self._selected_video_mode_name()
        target_mode_name = self.video_target_combo.currentText()
        target_limit_mb = self.TARGET_LIMITS.get(target_mode_name, 0)
        if target_mode_name == "Свой лимит":
            target_mode_name = "По лимиту"
            target_limit_mb = self.custom_limit_spin.value()

        if mode_name != "Свои параметры":
            preset_data = self.MODE_PRESETS[mode_name]
            return VideoSettings(
                mode_name=mode_name,
                codec=preset_data["codec"],
                preset=preset_data["preset"],
                resolution=preset_data["resolution"],
                keep_audio=True,
                crf=preset_data["crf"],
                target_mode="По CRF" if self.video_target_combo.currentText() == "По CRF" else target_mode_name,
                target_limit_mb=target_limit_mb,
            )

        return VideoSettings(
            mode_name=mode_name,
            codec=self.codec_combo.currentText(),
            preset=self.preset_combo.currentText(),
            resolution=self.resolution_combo.currentText(),
            keep_audio=self.keep_audio_checkbox.isChecked(),
            crf=self.crf_slider.value(),
            target_mode="По CRF" if self.video_target_combo.currentText() == "По CRF" else target_mode_name,
            target_limit_mb=target_limit_mb,
        )

    def _collect_image_settings(self) -> ImageSettings:
        dimension_text = self.max_dimension_combo.currentText()
        max_dimension = 0 if dimension_text == "Оригинал" else int(dimension_text)
        return ImageSettings(
            quality=self.image_quality_slider.value(),
            max_dimension=max_dimension,
            convert_to_jpg=self.convert_to_jpg_checkbox.isChecked(),
            keep_metadata=self.keep_metadata_checkbox.isChecked(),
        )

    def _build_output_dir(self, input_path: Path) -> Path:
        output_dir = Path(self.output_dir_edit.text().strip() or self.default_output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        return output_dir

    def _validate_selection(self, path: Optional[Path]) -> Optional[str]:
        if path is None:
            return "Сначала выберите файл или папку."
        if not path.exists():
            return "Выбранный путь не существует."

        processing_type = self._selected_processing_type(path)
        if processing_type == "video" and not is_video_file(path):
            return "Для видео-режима нужен поддерживаемый видеофайл."
        if processing_type == "images":
            if path.is_file() and not is_image_file(path):
                return "Для фото-режима нужен файл изображения или папка с изображениями."
            if path.is_dir() and not any(iter_supported_images(path)):
                return "В выбранной папке нет поддерживаемых изображений."
        if processing_type == "unknown":
            return "Поддерживаются видеофайлы, изображения и папки с изображениями."
        return None

    def handle_selected_path(self, path: Path) -> None:
        error = self._validate_selection(path) if self.selected_path else None
        self.selected_path = path
        self.path_edit.setText(str(path))
        self._append_log(f"Выбрано: {path}")
        if error:
            self._append_log(f"Предупреждение: {error}")

    def select_input_file(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Выберите файл",
            str(Path.home()),
            (
                "Медиафайлы (*.mp4 *.mkv *.mov *.avi *.wmv *.flv *.webm *.m4v *.ts "
                "*.jpg *.jpeg *.png *.webp *.bmp *.tif *.tiff *.heic *.heif);;Все файлы (*)"
            ),
        )
        if file_path:
            self.handle_selected_path(Path(file_path))

    def select_input_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Выберите папку с изображениями", str(Path.home()))
        if folder:
            self.handle_selected_path(Path(folder))

    def select_output_dir(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self,
            "Выберите папку результата",
            self.output_dir_edit.text() or str(self.default_output_dir),
        )
        if folder:
            self.output_dir_edit.setText(folder)

    def start_processing(self) -> None:
        if self.worker is not None:
            return
        validation_error = self._validate_selection(self.selected_path)
        if validation_error:
            QMessageBox.warning(self, "Ошибка", validation_error)
            return

        assert self.selected_path is not None

        ffmpeg_path = shutil.which("ffmpeg")
        ffprobe_path = shutil.which("ffprobe")
        if not ffmpeg_path:
            QMessageBox.critical(
                self,
                "FFmpeg не найден",
                "FFmpeg не найден в PATH.\n\nУстановите FFmpeg и перезапустите приложение.",
            )
            return

        processing_type = self._selected_processing_type(self.selected_path)
        if processing_type == "video" and not ffprobe_path:
            QMessageBox.critical(
                self,
                "ffprobe не найден",
                "Для точного расчёта размера видео нужен ffprobe из пакета FFmpeg.",
            )
            return

        try:
            output_dir = self._build_output_dir(self.selected_path)
        except OSError as exc:
            QMessageBox.critical(self, "Ошибка папки", f"Не удалось подготовить папку результата:\n{exc}")
            return

        self.last_output_dir = output_dir
        self.log_output.clear()
        self.progress_bar.setValue(0)
        self._append_log(f"FFmpeg: {ffmpeg_path}")
        if ffprobe_path:
            self._append_log(f"ffprobe: {ffprobe_path}")
        self._append_log(f"Источник: {self.selected_path}")
        self._append_log(f"Папка результата: {output_dir}")
        self._append_log(f"Сценарий: {'Видео' if processing_type == 'video' else 'Фото'}")

        self.worker = MediaWorker(
            input_path=self.selected_path,
            output_dir=output_dir,
            video_settings=self._collect_video_settings(),
            image_settings=self._collect_image_settings(),
        )
        self.worker.progress_changed.connect(self.progress_bar.setValue)
        self.worker.log_message.connect(self._append_log)
        self.worker.finished_success.connect(self._processing_finished)
        self.worker.failed.connect(self._processing_failed)
        self.worker.state_changed.connect(self._set_running_state)
        self.worker.finished.connect(self._dispose_worker)
        self.worker.start()

    def cancel_processing(self) -> None:
        if self.worker and self.worker.isRunning():
            self._append_log("Отмена запрошена. Ожидаем корректное завершение текущей операции...")
            self.worker.cancel()
            self.stop_button.setEnabled(False)

    def _set_running_state(self, running: bool) -> None:
        self.start_button.setEnabled(not running)
        self.stop_button.setEnabled(running)
        self.select_file_button.setEnabled(not running)
        self.select_folder_button.setEnabled(not running)
        self.output_dir_button.setEnabled(not running)
        self.open_result_button.setEnabled(bool(self.last_output_dir and self.last_output_dir.exists()) and not running)

    def _processing_finished(self, summary: str) -> None:
        self.open_result_button.setEnabled(True)
        self._append_log(summary)
        QMessageBox.information(self, "Готово", summary)

    def _processing_failed(self, message: str) -> None:
        self.open_result_button.setEnabled(bool(self.last_output_dir and self.last_output_dir.exists()))
        self._append_log(message)
        QMessageBox.warning(self, "Статус обработки", message)

    def _dispose_worker(self) -> None:
        if not self.worker:
            return
        self.worker.deleteLater()
        self.worker = None

    def open_result_folder(self) -> None:
        target = self.last_output_dir or Path(self.output_dir_edit.text().strip() or self.default_output_dir)
        if not target.exists():
            QMessageBox.information(self, "Папка недоступна", "Папка результата пока не создана.")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self.worker and self.worker.isRunning():
            answer = QMessageBox.question(
                self,
                "Подтверждение",
                "Обработка ещё выполняется. Остановить её и закрыть приложение?",
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.worker.cancel()
            if not self.worker.wait(5000):
                event.ignore()
                return
        event.accept()


def ensure_dependencies_or_exit() -> bool:
    missing = []
    if not shutil.which("ffmpeg"):
        missing.append("FFmpeg")
    if not shutil.which("ffprobe"):
        missing.append("ffprobe")

    if not missing:
        return True

    message = QMessageBox()
    message.setIcon(QMessageBox.Icon.Critical)
    message.setWindowTitle("Зависимости не найдены")
    message.setText("Не найдены обязательные инструменты в PATH: " + ", ".join(missing))
    message.setInformativeText(
        "Установите FFmpeg, убедитесь что ffmpeg.exe и ffprobe.exe доступны из PATH, "
        "а затем перезапустите приложение."
    )
    message.exec()
    return False


def main() -> int:
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    app = QApplication(sys.argv)
    if not ensure_dependencies_or_exit():
        return 1

    window = MainWindow()
    apply_theme(window, 'Compresso', 'Меньше размер. Больше возможностей. Видео и фотографии под вашим контролем.', ('start_button',))
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
