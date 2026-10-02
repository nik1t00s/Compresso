from pathlib import Path
from PIL import Image
from video_compressor import MediaWorker, VideoSettings, ImageSettings

def test_real_photo_conversion_preserves_input(tmp_path):
    source=tmp_path/'original.png'
    Image.new('RGB',(800,400),'navy').save(source)
    original=source.read_bytes()
    output=tmp_path/'result'; output.mkdir()
    worker=MediaWorker(source,output,VideoSettings('Баланс','libx264','medium','Оригинал',True,23,'CRF',20),ImageSettings(82,200,True,False))
    target, *_=worker._compress_single_image(source)
    with Image.open(target) as image:
        assert image.size==(200,100)
        assert image.format=='JPEG'
    assert source.read_bytes()==original
