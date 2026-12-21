#!/usr/bin/env python3
"""Local synthetic video timing and receiver-side application delay experiment."""
import json, re, socket, statistics, subprocess, sys, threading, time
from pathlib import Path
import psutil

N=200
PAT=re.compile(r'\bn:\s*(\d+)\s+pts:')

def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));return sock.getsockname()[1]

def collect(p,frames):
    for line in p.stderr:
        if 'showinfo' not in line:continue
        m=PAT.search(line)
        if m:frames[int(m.group(1))]=time.monotonic()

def run_case(pressure=False):
    port=free_port();url=f'rtmp://127.0.0.1:{port}/live/timing';src={};dst={};workers=[];processes=[]
    try:
        rx=subprocess.Popen(['ffmpeg','-nostdin','-hide_banner','-v','info','-listen','1','-analyzeduration','300000','-probesize','32768','-i',url,'-map','0:v','-vf','showinfo','-f','null','-'],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True,bufsize=1);processes.append(rx)
        rd=threading.Thread(target=collect,args=(rx,dst));rd.start();time.sleep(.5)
        if pressure:
            # Fixed local CPU work for a bounded period; no external network or data.
            for _ in range(2):
                p=subprocess.Popen([sys.executable,'-c','import hashlib,time; end=time.monotonic()+12; data=b"x"*1048576; exec("while time.monotonic()<end: hashlib.sha256(data).digest()")']);workers.append(p)
        tx=subprocess.Popen(['ffmpeg','-nostdin','-hide_banner','-v','info','-re','-f','lavfi','-i','testsrc2=size=1280x720:rate=25:duration=8','-vf','showinfo','-c:v','libx264','-threads','4','-preset','veryfast','-pix_fmt','yuv420p','-g','50','-bf','0','-an','-f','flv',url],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,text=True,bufsize=1);processes.append(tx)
        td=threading.Thread(target=collect,args=(tx,src));td.start();t=time.monotonic();peak=0;cpu=0
        while tx.poll() is None:
            if time.monotonic()-t>20:raise TimeoutError('sender timeout')
            try:
                proc=psutil.Process(tx.pid);peak=max(peak,proc.memory_info().rss/2**20);ct=proc.cpu_times();cpu=ct.user+ct.system
            except psutil.Error:pass
            time.sleep(.1)
        rx.wait(timeout=12);td.join(3);rd.join(3)
        good=sorted(src.keys() & dst.keys());d=[1000*(dst[i]-src[i]) for i in good];steady=d[5:] if len(d)>5 else d
        result={'case':'two_worker_pressure' if pressure else 'baseline','source_frames':len(src),'decoded_frames':len(dst),'matched_frames':len(good),'first_frame_ms':round(d[0],3) if d else None,'median_ms':round(statistics.median(steady),3) if steady else None,'p95_ms':round(sorted(steady)[min(len(steady)-1,int(len(steady)*.95))],3) if steady else None,'sampled_peak_rss_mib':round(peak,2),'sampled_cpu_core_equiv':round(cpu/max(time.monotonic()-t,.1),2),'sender_exit':tx.returncode,'receiver_exit':rx.returncode}
        result['pass']=len(src)==len(dst)==len(good)==N and min(d,default=-1)>=0 and tx.returncode==rx.returncode==0
        return result
    finally:
        for p in processes+workers:
            if p.poll() is None:
                p.terminate()
                try:p.wait(3)
                except subprocess.TimeoutExpired:p.kill();p.wait()

if __name__=='__main__':
    result={'scope':'720p25 synthetic local software video timing, pre-encode frame log to decoded frame log; no camera or network loss; receiver probe limited to 300ms; no concurrent endurance test','results':[run_case(),run_case(True)]}
    result['pass']=all(x['pass'] for x in result['results']);path=Path('timing-result.json')
    if path.exists():raise RuntimeError('output exists; preserve prior evidence')
    path.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2));sys.exit(0 if result['pass'] else 1)
