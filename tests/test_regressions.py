import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
from unittest.mock import patch
import pytest
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from compresso_core import MediaEngine,VideoSettings,ImageSettings,Cancelled,inspect_inputs
from worker import Service

def process(source,output,**settings):
    return MediaEngine().process_file(source,output,VideoSettings.parse(None),ImageSettings.parse(settings))

def photo(path,mode='RGB',size=(800,400)):
    Image.new(mode,size,(20,80,170,0) if mode=='RGBA' else (20,80,170)).save(path)
    return path

def test_resize_preserves_original_and_existing_results(tmp_path):
    source=photo(tmp_path/'original.png');digest=hashlib.sha256(source.read_bytes()).hexdigest()
    out=tmp_path/'out';out.mkdir();existing=out/'original_compressed.jpg';existing.write_bytes(b'previous result')
    result=process(source,out,max_dimension=200)
    assert existing.read_bytes()==b'previous result'
    assert Path(result['output']).name=='original_compressed_2.jpg'
    with Image.open(result['output']) as image: assert image.size==(200,100)
    assert hashlib.sha256(source.read_bytes()).hexdigest()==digest
    assert not list(out.glob('.compresso-*'))

def test_transparency_white_jpeg_and_alpha_png(tmp_path):
    source=photo(tmp_path/'alpha.png','RGBA',(10,10))
    jpeg=process(source,tmp_path/'out')
    png=process(source,tmp_path/'out',convert_to_jpg=False)
    with Image.open(jpeg['output']) as image: assert image.getpixel((0,0))==(255,255,255)
    with Image.open(png['output']) as image: assert image.getpixel((0,0))[3]==0

@pytest.mark.parametrize('extension',['jpg','png'])
def test_exif_removed_or_preserved_with_correct_orientation(tmp_path,extension):
    source=tmp_path/f'camera.{extension}';exif=Image.Exif();exif[274]=6;exif[271]='Test camera'
    Image.new('RGB',(80,40),'red').save(source,exif=exif)
    for preserve in (False,True):
        result=process(source,tmp_path/'out',convert_to_jpg=False,keep_metadata=preserve)
        with Image.open(result['output']) as image:
            assert image.size==(40,80)
            assert (image.getexif().get(271)=='Test camera') == preserve
            assert image.getexif().get(274,1)==1

def test_folder_import_filters_and_deduplicates(tmp_path):
    first=photo(tmp_path/'one.png');(tmp_path/'video.mp4').write_bytes(b'fixture');(tmp_path/'note.txt').write_text('fixture')
    result=inspect_inputs([str(tmp_path),str(first)])
    assert [item['name'] for item in result['files']]==['one.png']
    assert inspect_inputs([str(tmp_path/'missing.jpg')])['warnings']

def test_failure_and_cancel_leave_no_partial_files(tmp_path):
    source=tmp_path/'broken.jpg';source.write_bytes(b'not an image');out=tmp_path/'out'
    with pytest.raises(ValueError):process(source,out)
    assert list(out.iterdir())==[]
    source=photo(tmp_path/'valid.png');engine=MediaEngine();engine.cancel()
    with pytest.raises(Cancelled):engine.process_file(source,out,VideoSettings(),ImageSettings())
    assert list(out.iterdir())==[]

@pytest.mark.parametrize('settings',[{'quality':0},{'quality':True},{'max_dimension':-1},{'convert_to_jpg':'yes'}])
def test_invalid_image_settings(settings):
    with pytest.raises(ValueError):ImageSettings.parse(settings)

@pytest.mark.parametrize('duration',['NaN','inf','-1','0'])
def test_bad_probe_duration(duration):
    reply=subprocess.CompletedProcess([],0,json.dumps({'format':{'duration':duration}}),'')
    with patch('compresso_core.shutil.which',return_value='ffprobe'),patch('compresso_core.subprocess.run',return_value=reply):
        with pytest.raises(ValueError):MediaEngine().probe_duration(Path('fixture.mp4'))

def test_queue_continues_after_bad_file(tmp_path):
    broken=tmp_path/'bad.jpg';broken.write_bytes(b'broken');good=photo(tmp_path/'good.png')
    events=[];service=Service(events.append)
    service.start({'paths':[str(broken),str(good)],'output':str(tmp_path/'out')});service.thread.join(10)
    assert not service.thread.is_alive()
    state=service.snapshot();assert state['status']=='completed'
    assert [item['status'] for item in state['items']]==['error','success']
    revisions=[event['payload']['revision'] for event in events]
    assert revisions==sorted(set(revisions))

def test_cancel_running_queue_cleans_owned_output(tmp_path):
    source=photo(tmp_path/'photo.png');began=threading.Event();service=Service(lambda value:None)
    def slow(engine,*args):
        began.set();engine.cancelled.wait(5);engine.check_cancel()
    with patch.object(MediaEngine,'image',slow):
        service.start({'paths':[str(source)],'output':str(tmp_path/'out')});assert began.wait(3)
        service.handle('cancel',{});service.thread.join(5)
    assert service.snapshot()['status']=='cancelled'
    assert list((tmp_path/'out').iterdir())==[]

@pytest.fixture
def clip(tmp_path):
    if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):pytest.skip('FFmpeg unavailable')
    source=tmp_path/'video.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=320x180:rate=24','-f','lavfi','-i','sine=frequency=440','-t','2','-c:v','libx264','-preset','ultrafast','-c:a','aac',str(source)],check=True,capture_output=True)
    return source

@pytest.mark.parametrize('codec,limit,audio',[('H.264',0,True),('H.264',1,False),('H.265',1,False)])
def test_real_video_codecs_limits_and_audio(clip,tmp_path,codec,limit,audio):
    original=clip.read_bytes();out=tmp_path/'out'
    settings=VideoSettings.parse({'mode':'custom','codec':codec,'preset':'ultrafast','limit_mb':limit,'keep_audio':audio})
    result=MediaEngine().process_file(clip,out,settings,ImageSettings())
    report=subprocess.run(['ffprobe','-v','error','-show_streams','-of','json',result['output']],check=True,capture_output=True,text=True)
    streams=json.loads(report.stdout)['streams'];video=next(item for item in streams if item['codec_type']=='video')
    assert (video['width'],video['height'])==(320,180)
    assert video['codec_name']==('h264' if codec=='H.264' else 'hevc')
    assert any(item['codec_type']=='audio' for item in streams)==audio
    assert not limit or result['after']<=1024*1024
    assert clip.read_bytes()==original
    assert not list(out.glob('.compresso-*'))

def test_worker_json_protocol_and_eof_shutdown():
    worker=Path(__file__).resolve().parents[1]/'backend/worker.py'
    reply=subprocess.run([sys.executable,'-u',str(worker)],input='{"id":1,"method":"health"}\n',capture_output=True,text=True,encoding='utf-8',timeout=10)
    assert reply.returncode==0
    assert json.loads(reply.stdout)['result']['pillow']
