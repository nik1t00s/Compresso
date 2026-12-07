"""JSON-lines service; stdout is protocol only, stdin EOF stops owned tasks."""
from __future__ import annotations
import json
import shutil
import sys
import threading
import uuid
from pathlib import Path
from PIL import __version__ as pillow_version
from compresso_core import MediaEngine,VideoSettings,ImageSettings,Cancelled,inspect_inputs

class Service:
    def __init__(self,send):
        self.send=send;self.lock=threading.RLock();self.state=None;self.thread=None;self.engine=None

    def snapshot(self):
        with self.lock:return json.loads(json.dumps(self.state,ensure_ascii=False))

    def emit(self):
        with self.lock:
            self.state['revision']+=1
            snapshot=self.snapshot()
        self.send({'event':'job','payload':snapshot})

    def change_progress(self,index,progress):
        with self.lock:
            percent=int(progress)
            if self.state['items'][index]['progress']==percent:return
            self.state['items'][index]['progress']=percent
            self.state['progress']=round((index+percent/100)/len(self.state['items'])*100)
        self.emit()

    def log(self,text):
        with self.lock:self.state['logs']=(self.state['logs']+[str(text)[-1200:]])[-100:]

    def start(self,params):
        with self.lock:
            if self.thread and self.thread.is_alive():raise ValueError('Обработка уже выполняется.')
            inspected=inspect_inputs(params.get('paths'))
            if not inspected['files']:raise ValueError('В очереди нет поддерживаемых файлов.')
            if inspected['warnings']:raise ValueError('\n'.join(inspected['warnings']))
            output=params.get('output','')
            if not isinstance(output,str) or not Path(output).is_absolute():raise ValueError('Выберите папку результатов.')
            video=VideoSettings.parse(params.get('video'));image=ImageSettings.parse(params.get('image'))
            self.state={'revision':0,'id':str(uuid.uuid4()),'status':'running','progress':0,'output_directory':str(Path(output).resolve()),'items':[{**item,'status':'queued','progress':0,'error':'','output':None} for item in inspected['files']],'logs':[]}
            # Create the cancellation event before the worker thread can start.
            self.engine=MediaEngine(log=self.log)
            self.thread=threading.Thread(target=self.run,args=(Path(output),video,image),daemon=True)
            self.emit();self.thread.start();return self.snapshot()

    def run(self,output,video,image):
        try:
            for index in range(len(self.state['items'])):
                with self.lock:
                    item=self.state['items'][index]
                    if self.engine.cancelled.is_set():
                        item['status']='cancelled';continue
                    item['status']='running';source=Path(item['path'])
                self.emit();self.engine.progress=lambda value,i=index:self.change_progress(i,value)
                try:
                    result=self.engine.process_file(source,output,video,image)
                    with self.lock:item.update(result,status='success',progress=100)
                    self.log(f'Готово: {source.name}')
                except Cancelled:
                    with self.lock:item['status']='cancelled'
                except Exception as error:
                    with self.lock:item.update(status='error',error=str(error))
                    self.log(f'{source.name}: {error}')
                self.emit()
        finally:
            with self.lock:
                cancelled=self.engine.cancelled.is_set()
                self.state['status']='cancelled' if cancelled else 'completed'
                if not cancelled:self.state['progress']=100
            self.emit()

    def handle(self,method,params):
        if method=='health':return {'ffmpeg':bool(shutil.which('ffmpeg')),'ffprobe':bool(shutil.which('ffprobe')),'pillow':pillow_version,'bundled':bool(getattr(sys,'frozen',False))}
        if method=='inspect':return inspect_inputs(params.get('paths'))
        if method=='snapshot':return self.snapshot()
        if method=='start':return self.start(params)
        if method=='cancel':
            with self.lock:
                if self.state and self.state['status']=='running':self.state['status']='cancelling';self.engine.cancel()
            self.emit() if self.state else None
            return True
        if method=='shutdown':
            if self.engine:self.engine.cancel()
            return True
        raise ValueError('Неизвестная команда.')

def main():
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    if hasattr(sys.stdin,'reconfigure'):sys.stdin.reconfigure(encoding='utf-8')
    writer_lock=threading.Lock()
    def send(value):
        with writer_lock:
            try:print(json.dumps(value,ensure_ascii=False),flush=True)
            except (BrokenPipeError,OSError):pass
    service=Service(send)
    try:
        for line in sys.stdin:
            request=None
            try:
                request=json.loads(line)
                result=service.handle(request['method'],request.get('params') or {})
                send({'id':request['id'],'result':result})
                if request['method']=='shutdown':break
            except Exception as error:
                send({'id':request.get('id') if isinstance(request,dict) else None,'error':str(error)})
    finally:
        if service.engine:service.engine.cancel()
        if service.thread:service.thread.join(timeout=8)

if __name__=='__main__':main()
