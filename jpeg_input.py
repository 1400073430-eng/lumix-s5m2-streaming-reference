#!/usr/bin/env python3
"""Independent host-side JPEG sequence adapter; not a camera driver."""
import argparse, io, subprocess
from pathlib import Path
from urllib.parse import urlsplit
from PIL import Image

MAX_BYTES=8*1024*1024
MAX_PIXELS=3840*2160
Image.MAX_IMAGE_PIXELS=MAX_PIXELS

def checked_jpeg(data):
    if not 4 <= len(data) <= MAX_BYTES or not data.startswith(b'\xff\xd8') or not data.endswith(b'\xff\xd9'):
        raise ValueError('invalid JPEG length or markers')
    with Image.open(io.BytesIO(data)) as im:
        if im.format!='JPEG' or im.width*im.height>MAX_PIXELS:
            raise ValueError('invalid JPEG format or dimensions')
        im.verify()
    # Verify actual decode, not only headers.
    with Image.open(io.BytesIO(data)) as im:
        im.load()
        return im.size

def collect(directory):
    files=sorted(Path(directory).glob('*.jpg'))
    if not files: raise ValueError('no JPEG frames')
    size=None
    for i,p in enumerate(files):
        if p.name!=f'{i:06d}.jpg': raise ValueError('missing or unordered frame index')
        if p.stat().st_size>MAX_BYTES: raise ValueError('oversized JPEG')
        s=checked_jpeg(p.read_bytes())
        if size is None: size=s
        elif s!=size: raise ValueError('inconsistent input dimensions')
    return files,size

def stream(directory, fps, target, width=1280, height=720):
    if fps not in (25,30) or (width,height) not in ((1280,720),(1920,1080)):
        raise ValueError('unsupported reference profile')
    files,size=collect(directory)
    u=urlsplit(target)
    if u.scheme!='rtmp' or u.hostname!='127.0.0.1' or not u.port or u.username is not None or u.password is not None:
        raise ValueError('reference test is loopback-only')
    cmd=['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-re','-f','image2','-framerate',str(fps),'-i',str(Path(directory)/'%06d.jpg'),
         '-f','lavfi','-i','anullsrc=r=48000:cl=stereo','-map','0:v:0','-map','1:a:0',
         '-vf',f'scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2:in_range=full:out_range=limited,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1',
         '-pix_fmt','yuv420p','-color_range','tv','-c:v','libx264','-preset','veryfast','-b:v','4M','-maxrate','4M','-bufsize','2M','-g',str(fps*2),'-c:a','aac','-b:a','128k','-shortest','-f','flv',target]
    subprocess.run(cmd,check=True,timeout=max(30,len(files)/fps+20))
    return {'input_size':size,'input_frames':len(files),'fps':fps,'output_size':[width,height],'audio_source':'synthetic silence, not camera audio'}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('directory');p.add_argument('--fps',type=int,default=25);p.add_argument('--target',required=True);p.add_argument('--width',type=int,default=1280);p.add_argument('--height',type=int,default=720);a=p.parse_args();print(stream(a.directory,a.fps,a.target,a.width,a.height))
