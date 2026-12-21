"""Independent raw video/PCM adapter for synthetic local inputs. No camera firmware access."""
from pathlib import Path
from fractions import Fraction
import subprocess as sp

PIXEL_BYTES={"yuv420p":Fraction(3,2),"nv12":Fraction(3,2),"yuyv422":Fraction(2,1)}
def inspect_inputs(video,audio,w,h,fps,pixel,sample_rate=48000,channels=2):
    if pixel not in PIXEL_BYTES or w<=0 or h<=0 or w%2 or h%2 or w>3840 or h>2160:raise ValueError("unsupported shape or pixel format")
    f=Fraction(fps)
    if f<=0 or f>60 or channels!=2 or sample_rate!=48000:raise ValueError("unsupported rate or channel count")
    frame=int(w*h*PIXEL_BYTES[pixel])
    vsize=Path(video).stat().st_size; asize=Path(audio).stat().st_size
    if not vsize or vsize%frame:raise ValueError("incomplete video frame")
    if not asize or asize%(channels*2):raise ValueError("incomplete PCM sample")
    n=vsize//frame; samples=asize//(channels*2)
    if abs(Fraction(n,1)/f-Fraction(samples,sample_rate))>Fraction(1,20):raise ValueError("video and audio duration mismatch")
    return {"frames":n,"sample_frames":samples,"frame_bytes":frame,"duration_s":float(Fraction(n,1)/f)}

def encode(video,audio,output,w,h,fps,pixel):
    meta=inspect_inputs(video,audio,w,h,fps,pixel)
    command=["ffmpeg","-nostdin","-v","error","-y","-f","rawvideo","-pixel_format",pixel,"-video_size",f"{w}x{h}","-framerate",str(fps),"-i",str(video),"-f","s16le","-ar","48000","-ac","2","-i",str(audio),"-map","0:v","-map","1:a","-c:v","libx264","-threads","4","-preset","veryfast","-pix_fmt","yuv420p","-b:v","4M","-maxrate","4M","-bufsize","2M","-g","50","-bf","0","-c:a","aac","-ar","48000","-ac","2","-b:a","128k","-f","flv",str(output)]
    sp.run(command,check=True,timeout=45)
    return meta
