#!/usr/bin/env python3
"""Independent, local-only audiovisual streaming reference. No camera firmware integration."""
import argparse, json, os, signal, subprocess, sys, threading, time
from pathlib import Path
from urllib.parse import urlsplit

PROFILES = {}
for standard, f30, f60, labels in (("ntsc","30000/1001","60000/1001",(30,60)),("pal","25","50",(25,50))):
    low,high=labels
    for name,w,h,rate,mbps,kind in (
        (f"4k{low}-12.5m",3840,2160,f30,12.5,"usb-only"),
        (f"fhd{high}-16m",1920,1080,f60,16,"wifi-rtmps-restricted"),
        (f"fhd{high}-8m",1920,1080,f60,8,"both"),
        (f"fhd{low}-6m",1920,1080,f30,6,"both"),
        (f"fhd{low}-3m",1920,1080,f30,3,"both"),
        (f"hd{high}-6m",1280,720,f60,6,"both"),
        (f"hd{low}-4m",1280,720,f30,4,"both")):
        PROFILES[f"{standard}-{name}"]={"width":w,"height":h,"fps":rate,"mbps":mbps,"connection":kind}

def validate(profile, url, connection, ca):
    if profile not in PROFILES:raise ValueError("unknown profile")
    p=PROFILES[profile]; u=urlsplit(url)
    if u.scheme not in ("rtmp","rtmps") or u.hostname not in ("127.0.0.1","localhost","::1") or not u.port or not u.path.strip("/") or u.username or u.password or u.query or u.fragment:
        raise ValueError("only explicit local RTMP(S) test endpoints are accepted")
    if p["connection"]=="usb-only" and connection!="usb":raise ValueError("4K documented as USB tethering only")
    if p["connection"]=="wifi-rtmps-restricted" and connection=="wifi" and u.scheme=="rtmps":raise ValueError("16M FHD Wi-Fi RTMPS is restricted in public manual")
    if u.scheme=="rtmps" and (not ca or not Path(ca).is_file()):raise ValueError("RTMPS requires a trusted local CA file; verification cannot be disabled")
    return p,u.scheme

def make_command(profile,url,connection,ca,duration):
    p,scheme=validate(profile,url,connection,ca)
    rate=str(int(p["mbps"]*1_000_000));fps=p["fps"]
    from fractions import Fraction
    return ["ffmpeg","-nostdin","-hide_banner","-loglevel","error","-nostats","-progress","pipe:1",
            "-re","-f","lavfi","-i",f"testsrc2=size={p['width']}x{p['height']}:rate={fps}",
            "-re","-f","lavfi","-i","aevalsrc=0.2*sin(2*PI*440*t)|0.2*sin(2*PI*880*t):s=48000:c=stereo",
            "-t",str(duration),"-map","0:v","-map","1:a","-c:v","libx264","-threads","4","-preset","veryfast",
            "-pix_fmt","yuv420p","-b:v",rate,"-minrate",rate,"-maxrate",rate,"-bufsize",str(int(rate)//2),
            "-x264-params","nal-hrd=cbr:force-cfr=1","-g",str(round(2*float(Fraction(fps)))),"-bf","0",
            "-c:a","aac","-b:a","128k","-ar","48000","-ac","2"] + (["-tls_verify","1","-ca_file",str(ca)] if scheme=="rtmps" else []) + ["-f","flv",url]

def run(args):
    cmd=make_command(args.profile,args.url,args.connection,args.ca_file,args.duration)
    stop=threading.Event()
    previous={}
    def request_stop(*_):stop.set()
    for sig in (signal.SIGINT,signal.SIGTERM):
        previous[sig]=signal.signal(sig,request_stop)
    t0=time.monotonic(); state_lock=threading.Lock()
    def event(kind,**fields):
        with state_lock:print(json.dumps({"event":kind,"elapsed_s":round(time.monotonic()-t0,3),**fields},ensure_ascii=False),flush=True)
    event("configured",profile=args.profile,connection_class=args.connection,source="synthetic")
    try:
        for attempt in range(1,args.attempts+1):
            if stop.is_set():break
            event("connecting",attempt=attempt)
            with subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=1) as p:
                frames=[0]; peak=[0.0]; errors=[]
                def progress():
                    for line in p.stdout:
                        if line.startswith("frame="):
                            try:n=int(line.split("=",1)[1])
                            except ValueError:continue
                            if n>0 and frames[0]==0:event("streaming",attempt=attempt,frame=n)
                            frames[0]=n
                def err_reader():
                    for line in p.stderr:
                        if len(errors)<10:errors.append(line.strip())
                readers=[threading.Thread(target=progress),threading.Thread(target=err_reader)]
                for reader in readers:reader.start()
                deadline=time.monotonic()+args.duration+30
                reason="exit"
                try:
                    while p.poll() is None:
                        if os.name=="posix":
                            try:
                                for line in Path(f"/proc/{p.pid}/status").read_text().splitlines():
                                    if line.startswith("VmRSS:"):peak[0]=max(peak[0],int(line.split()[1])/1024);break
                            except OSError:pass
                        if stop.wait(.1):reason="requested";break
                        if time.monotonic()>deadline:reason="timeout";break
                    if p.poll() is None:
                        if reason=="requested":event("stopping",attempt=attempt)
                        p.send_signal(signal.SIGINT)
                        try:p.wait(5)
                        except subprocess.TimeoutExpired:p.kill();p.wait()
                finally:
                    for reader in readers:reader.join(5)
                    if p.poll() is None:p.kill();p.wait()
                event("attempt_end",attempt=attempt,exit_code=p.returncode,frames_reported=frames[0],peak_rss_mib=round(peak[0],2),reason=reason)
                if stop.is_set():break
                if p.returncode==0 and frames[0]>0 and reason=="exit":
                    event("finished",attempt=attempt);return 0
                if attempt<args.attempts:
                    event("retry_wait",attempt=attempt,seconds=min(4,args.retry_delay*2**(attempt-1)))
                    if stop.wait(min(4,args.retry_delay*2**(attempt-1))):break
        if stop.is_set():event("stopped");return 0
        event("failed",reason="retry_limit");return 1
    finally:
        for sig,handler in previous.items():signal.signal(sig,handler)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list-profiles",action="store_true")
    parser.add_argument("--profile",default="pal-fhd25-6m")
    parser.add_argument("--connection",choices=["wifi","usb"],default="usb",help="validate public mode restrictions only (not physical USB/Wi-Fi)")
    parser.add_argument("--url",default="rtmp://127.0.0.1:1935/live/reference")
    parser.add_argument("--ca-file")
    parser.add_argument("--duration",type=int,default=12)
    parser.add_argument("--attempts",type=int,default=3)
    parser.add_argument("--retry-delay",type=float,default=1.0)
    args=parser.parse_args()
    if args.list_profiles:print(json.dumps(PROFILES,indent=2));return 0
    if not(1<=args.duration<=600 and 1<=args.attempts<=6 and .5<=args.retry_delay<=4):parser.error("bounded duration, attempts or retry delay out of range")
    try:return run(args)
    except (ValueError,OSError) as exc:parser.error(str(exc))

if __name__=="__main__":sys.exit(main())
