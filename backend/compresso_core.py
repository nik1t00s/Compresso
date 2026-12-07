"""Headless media processing. No GUI imports; inputs are never modified."""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import json
import math
import os
import shutil
import subprocess
import tempfile
import threading
from typing import Callable
from PIL import Image, ImageOps, UnidentifiedImageError

VIDEO_EXTENSIONS = {'.mp4','.mkv','.mov','.avi','.wmv','.flv','.webm','.m4v','.ts','.mpeg','.mpg'}
IMAGE_EXTENSIONS = {'.jpg','.jpeg','.png','.webp','.bmp','.tif','.tiff','.heic','.heif'}
PRESETS = {
    'fast': {'codec':'H.264','preset':'ultrafast','resolution':'720p','crf':31},
    'balanced': {'codec':'H.264','preset':'medium','resolution':'1080p','crf':24},
    'small': {'codec':'H.265','preset':'slow','resolution':'720p','crf':28},
}

class Cancelled(Exception):
    pass

@dataclass
class VideoSettings:
    mode: str = 'balanced'
    codec: str = 'H.264'
    preset: str = 'medium'
    resolution: str = '1080p'
    crf: int = 24
    keep_audio: bool = True
    limit_mb: int = 0

    @classmethod
    def parse(cls, value):
        value = value or {}
        settings = cls(**value)
        if settings.mode not in (*PRESETS,'custom'):
            raise ValueError('Неизвестный режим видео.')
        if settings.mode != 'custom':
            for key,item in PRESETS[settings.mode].items():
                setattr(settings,key,item)
        if settings.codec not in ('H.264','H.265') or settings.preset not in ('ultrafast','superfast','veryfast','faster','fast','medium','slow','slower','veryslow'):
            raise ValueError('Неизвестный кодек или пресет FFmpeg.')
        if settings.resolution not in ('original','2160p','1080p','720p','480p'):
            raise ValueError('Некорректное разрешение.')
        if type(settings.crf) is not int or not 0 <= settings.crf <= 51:
            raise ValueError('CRF должен быть от 0 до 51.')
        if type(settings.limit_mb) is not int or not 0 <= settings.limit_mb <= 102400:
            raise ValueError('Лимит размера должен быть от 0 до 102400 МБ.')
        if type(settings.keep_audio) is not bool:
            raise ValueError('Некорректная настройка аудио.')
        return settings

@dataclass
class ImageSettings:
    quality: int = 82
    max_dimension: int = 0
    convert_to_jpg: bool = True
    keep_metadata: bool = False

    @classmethod
    def parse(cls,value):
        settings = cls(**(value or {}))
        if type(settings.quality) is not int or not 1 <= settings.quality <= 100:
            raise ValueError('Качество фото должно быть от 1 до 100.')
        if type(settings.max_dimension) is not int or not 0 <= settings.max_dimension <= 16384:
            raise ValueError('Некорректный размер фото.')
        if type(settings.convert_to_jpg) is not bool or type(settings.keep_metadata) is not bool:
            raise ValueError('Некорректные настройки фото.')
        return settings

def inspect_inputs(paths):
    if not isinstance(paths,list) or not paths or len(paths)>500:
        raise ValueError('Выберите от 1 до 500 файлов или папок.')
    found=[];warnings=[];seen=set()
    for raw in paths:
        if not isinstance(raw,str) or not Path(raw).is_absolute():
            raise ValueError('Нужен полный путь к файлу или папке.')
        source=Path(raw).resolve()
        if not source.exists():
            warnings.append(f'Путь не найден: {source.name}');continue
        candidates=sorted(source.iterdir()) if source.is_dir() else [source]
        added=0
        for candidate in candidates:
            if not candidate.is_file() or candidate.is_symlink():
                continue
            suffix=candidate.suffix.lower()
            # Folder import preserves the old batch-photo scenario.
            kind='image' if suffix in IMAGE_EXTENSIONS else 'video' if suffix in VIDEO_EXTENSIONS and not source.is_dir() else None
            if not kind:
                if not source.is_dir(): warnings.append(f'Формат не поддерживается: {candidate.name}')
                continue
            resolved=str(candidate.resolve());key=os.path.normcase(resolved)
            if key in seen:continue
            seen.add(key);added+=1
            found.append({'path':resolved,'name':candidate.name,'kind':kind,'size':candidate.stat().st_size})
            if len(found)>500:
                raise ValueError('В одной очереди можно обработать не больше 500 файлов.')
        if source.is_dir() and not added:
            warnings.append(f'В папке «{source.name}» нет новых поддерживаемых фотографий.')
    return {'files':found,'warnings':warnings}

def reserve_result(directory:Path,source:Path,extension:str):
    for index in range(10000):
        suffix='' if not index else f'_{index+1}'
        result=directory/f'{source.stem}_compressed{suffix}{extension}'
        try:
            descriptor=os.open(result,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            os.close(descriptor);return result
        except FileExistsError:
            continue
    raise ValueError('Не удалось подобрать свободное имя результата.')

class MediaEngine:
    def __init__(self,progress:Callable[[float],None]=lambda value:None,log:Callable[[str],None]=lambda value:None):
        self.progress=progress;self.log=log;self.cancelled=threading.Event()
        self.lock=threading.Lock();self.process=None

    def check_cancel(self):
        if self.cancelled.is_set():raise Cancelled('Обработка остановлена.')

    def cancel(self):
        self.cancelled.set()
        with self.lock:
            if self.process and self.process.poll() is None:
                try:self.process.terminate()
                except OSError:pass

    def probe_duration(self,source):
        tool=shutil.which('ffprobe')
        if not tool:raise ValueError('FFprobe не найден. Установите FFmpeg и добавьте его в PATH.')
        self.check_cancel()
        result=subprocess.run([tool,'-v','error','-show_entries','format=duration','-of','json',str(source)],capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=20,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        self.check_cancel()
        if result.returncode:raise ValueError(result.stderr.strip() or 'Не удалось прочитать видео.')
        try:duration=float(json.loads(result.stdout)['format']['duration'])
        except (ValueError,TypeError,KeyError):raise ValueError('Не удалось определить длительность видео.')
        if not math.isfinite(duration) or duration<=0:raise ValueError('Длительность видео должна быть конечной и положительной.')
        return duration

    def run_ffmpeg(self,args,duration=0,offset=0,scale=1,cwd=None):
        tool=shutil.which('ffmpeg')
        if not tool:raise ValueError('FFmpeg не найден. Установите его и добавьте в PATH.')
        self.check_cancel();tail=[]
        command=[tool,'-hide_banner','-loglevel','warning','-nostats','-progress','pipe:1',*args]
        with self.lock:
            self.check_cancel()
            process=subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',cwd=cwd,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            self.process=process
        try:
            for raw in process.stdout:
                line=raw.strip()
                if line.startswith('out_time_us=') and duration:
                    try:self.progress(min(99,offset+float(line.split('=',1)[1])/1e6/duration*100*scale))
                    except ValueError:pass
                elif '=' not in line or not line.split('=',1)[0] in {'frame','fps','stream_0_0_q','bitrate','total_size','out_time_ms','out_time','dup_frames','drop_frames','speed','progress'}:
                    if line:tail=(tail+[line])[-15:];self.log(line)
                if self.cancelled.is_set() and process.poll() is None:process.terminate()
            code=process.wait(timeout=5)
            self.check_cancel()
            if code:raise ValueError('FFmpeg не смог обработать файл: '+'\n'.join(tail[-5:]))
        finally:
            if process.poll() is None:
                process.kill();process.wait(timeout=5)
            if process.stdout:process.stdout.close()
            with self.lock:self.process=None

    def image(self,source:Path,target:Path,settings:ImageSettings):
        if source.suffix.lower() in {'.heic','.heif'}:
            self.log('Конвертация HEIC/HEIF через FFmpeg.')
            with tempfile.TemporaryDirectory(prefix='.compresso-heic-',dir=target.parent) as directory:
                decoded=Path(directory)/'decoded.png'
                self.run_ffmpeg(['-y','-i',str(source),'-frames:v','1',str(decoded)])
                self.check_cancel();self.image(decoded,target,settings)
            return
        try:
            with Image.open(source) as original:
                exif=original.getexif();image=ImageOps.exif_transpose(original)
                if settings.max_dimension:
                    image.thumbnail((settings.max_dimension,settings.max_dimension),Image.Resampling.LANCZOS)
                if target.suffix.lower() in {'.jpg','.jpeg'}:
                    if image.mode in ('RGBA','LA') or 'transparency' in image.info:
                        rgba=image.convert('RGBA');background=Image.new('RGB',rgba.size,'white');background.paste(rgba,mask=rgba.getchannel('A'));image=background
                    else:image=image.convert('RGB')
                elif image.mode not in ('RGB','RGBA','L','LA','P'):
                    image=image.convert('RGB')
                if not settings.keep_metadata:
                    if image.mode == 'P' and 'transparency' in image.info:
                        image = image.convert('RGBA')
                    image.info.clear()
                options={'optimize':True}
                if target.suffix.lower() in {'.jpg','.jpeg'}:options.update(quality=settings.quality,progressive=True)
                elif target.suffix.lower()=='.webp':options.update(quality=settings.quality,method=6)
                elif target.suffix.lower()=='.png':options.update(compress_level=9)
                if settings.keep_metadata and exif:
                    exif[274]=1;options['exif']=exif.tobytes()
                self.check_cancel();image.save(target,**options)
        except (UnidentifiedImageError,Image.DecompressionBombError) as error:
            raise ValueError(f'Не удалось открыть изображение {source.name}.') from error

    def video(self,source:Path,target:Path,settings:VideoSettings):
        duration=self.probe_duration(source)
        codec='libx264' if settings.codec=='H.264' else 'libx265'
        common=['-y','-i',str(source),'-c:v',codec,'-preset',settings.preset,'-pix_fmt','yuv420p']
        if settings.resolution!='original':
            height=int(settings.resolution[:-1])
            common+=['-vf',f"scale=-2:min({height}\\,ih):force_original_aspect_ratio=decrease:force_divisible_by=2"]
        else:common+=['-vf','scale=trunc(iw/2)*2:trunc(ih/2)*2']
        audio=['-c:a','aac','-b:a','96k'] if settings.keep_audio else ['-an']
        if not settings.limit_mb:
            self.run_ffmpeg([*common,'-crf',str(settings.crf),*audio,'-movflags','+faststart',str(target)],duration)
            return
        cap=settings.limit_mb*1024*1024
        video_rate=int(cap*8*0.94/duration)-(96000 if settings.keep_audio else 0)
        if video_rate<16000:raise ValueError('Этот лимит слишком мал для длительности видео. Увеличьте его или отключите звук.')
        self.log('Кодирование в два прохода для выбранного лимита.')
        with tempfile.TemporaryDirectory(prefix='.compresso-pass-',dir=target.parent) as directory:
            for index in (1,2):
                passes=['-pass',str(index),'-passlogfile','encode'] if codec=='libx264' else ['-x265-params',f'pass={index}:stats=encode.stats']
                output=['-an','-f','null',os.devnull] if index==1 else [*audio,'-movflags','+faststart',str(target)]
                self.run_ffmpeg([*common,'-b:v',str(video_rate),*passes,*output],duration,offset=(index-1)*50,scale=.5,cwd=directory)
        if target.stat().st_size>cap:raise ValueError('Заданный лимит не достигнут. Увеличьте лимит или уменьшите разрешение.')

    def process_file(self,source:Path,output:Path,video:VideoSettings,image:ImageSettings):
        self.check_cancel();source=source.resolve();output=output.resolve()
        if not source.is_file():raise ValueError(f'Файл не найден: {source.name}')
        kind='video' if source.suffix.lower() in VIDEO_EXTENSIONS else 'image' if source.suffix.lower() in IMAGE_EXTENSIONS else None
        if not kind:raise ValueError('Неподдерживаемый формат файла.')
        output.mkdir(parents=True,exist_ok=True)
        extension='.mp4' if kind=='video' else '.jpg' if image.convert_to_jpg or source.suffix.lower() not in {'.jpg','.jpeg','.png','.webp'} else source.suffix.lower()
        final=reserve_result(output,source,extension)
        descriptor,temporary=tempfile.mkstemp(prefix='.compresso-',suffix=extension,dir=output);os.close(descriptor);temporary=Path(temporary)
        committed=False
        try:
            before=source.stat().st_size
            if kind=='video':self.video(source,temporary,video)
            else:self.image(source,temporary,image)
            self.check_cancel();after=temporary.stat().st_size
            if not after:raise ValueError('Обработчик создал пустой файл.')
            os.replace(temporary,final);committed=True;self.progress(100)
            return {'output':str(final),'before':before,'after':after,'saved_percent':round((1-after/before)*100,1) if before else 0}
        finally:
            if temporary.exists():temporary.unlink()
            if not committed and final.exists():final.unlink()
