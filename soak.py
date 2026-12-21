import subprocess as s,time,socket,json,psutil,sys,os
from pathlib import Path
D=Path.cwd();out=D/'capture.flv'
if out.exists():raise RuntimeError('existing capture; no overwrite')
with socket.socket() as q:q.bind(('127.0.0.1',0));port=q.getsockname()[1]
url=f'rtmp://127.0.0.1:{port}/live/reference'
t0=time.monotonic();samples=[];rx=tx=None
def save(name,obj):
    p=D/name;p.with_suffix('.new').write_text(json.dumps(obj,indent=2));p.with_suffix('.new').replace(p)
try:
    with open(D/'receiver.log','w') as rl,open(D/'sender.log','w') as sl:
        rx=s.Popen(['ffmpeg','-nostdin','-v','warning','-listen','1','-i',url,'-map','0','-c','copy','-f','flv',str(out)],stderr=rl,stdout=rl)
        time.sleep(.7)
        tx=s.Popen(['ffmpeg','-nostdin','-hide_banner','-v','warning','-re','-f','lavfi','-i','testsrc2=size=1920x1080:rate=25:duration=1800','-re','-f','lavfi','-i','aevalsrc=0.2*sin(2*PI*440*t)|0.2*sin(2*PI*880*t):s=48000:c=stereo:d=1800','-map','0:v','-map','1:a','-c:v','libx264','-threads','4','-preset','veryfast','-pix_fmt','yuv420p','-b:v','6M','-minrate','6M','-maxrate','6M','-bufsize','3M','-x264-params','nal-hrd=cbr:force-cfr=1','-g','50','-bf','0','-c:a','aac','-b:a','128k','-ar','48000','-ac','2','-f','flv',url],stderr=sl,stdout=s.DEVNULL)
        t=time.monotonic(); mon=psutil.Process(tx.pid)
        while tx.poll() is None:
            if rx.poll() is not None:raise RuntimeError(f'receiver exit early {rx.returncode}')
            try:
                ct=mon.cpu_times(); row={'elapsed_s':round(time.monotonic()-t,2),'rss_mib':round(mon.memory_info().rss/2**20,2),'cpu_s':round(ct.user+ct.system,2),'received_bytes':out.stat().st_size if out.exists() else 0};samples.append(row)
                save('heartbeat.json',{'status':'running','sample':row,'samples':len(samples)})
                if len(samples)==1 or len(samples)%6==0:print(json.dumps(row),flush=True)
            except psutil.Error:pass
            if time.monotonic()-t>1850:raise RuntimeError('sender bounded timeout')
            time.sleep(10)
        elapsed=time.monotonic()-t;save('heartbeat.json',{'status':'verifying','elapsed_s':round(elapsed,2),'samples':len(samples)})
        if tx.returncode!=0:raise RuntimeError(f'sender exit {tx.returncode}')
        if rx.wait(timeout=20)!=0:raise RuntimeError(f'receiver exit {rx.returncode}')
        print('1800-second transmission completed; verifying frames and timestamps',flush=True)
    info=json.loads(s.check_output(['ffprobe','-v','error','-count_frames','-show_streams','-of','json',str(out)],timeout=300))['streams']
    v=next(x for x in info if x['codec_type']=='video');a=next(x for x in info if x['codec_type']=='audio')
    pkt=json.loads(s.check_output(['ffprobe','-v','error','-show_packets','-show_entries','packet=stream_index,pts_time,duration_time','-of','json',str(out)],timeout=180))['packets']
    streams={}
    for idx,name in ((0,'video'),(1,'audio')):
        y=[x for x in pkt if x['stream_index']==idx];pts=[float(x['pts_time']) for x in y];streams[name]={'packets':len(y),'start_s':pts[0],'end_s':pts[-1]+float(y[-1].get('duration_time','0')),'max_gap_s':round(max(b-a for a,b in zip(pts,pts[1:])),3),'monotonic':all(b>a for a,b in zip(pts,pts[1:]))}
    s.run(['ffmpeg','-v','error','-xerror','-i',str(out),'-f','null','-'],check=True,timeout=300)
    rss=[x['rss_mib'] for x in samples if x['elapsed_s']>60];result={'scope':'independent local loopback synthetic testing, not camera or OEM','duration_s':round(elapsed,2),'video_frames':int(v['nb_read_frames']),'audio_frames':int(a['nb_read_frames']),'streams':streams,'decode_ok':True,'end_av_delta_ms':round(abs(streams['video']['end_s']-streams['audio']['end_s'])*1000,2),'peak_sender_rss_mib':max(x['rss_mib'] for x in samples),'steady_rss_first_mib':rss[0],'steady_rss_last_mib':rss[-1],'steady_rss_range_mib':[min(rss),max(rss)],'sampled_cpu_core_equiv':round(samples[-1]['cpu_s']/elapsed,2),'bytes':out.stat().st_size}
    result['pass']=result['video_frames']==45000 and elapsed>=1795 and streams['video']['monotonic'] and streams['audio']['monotonic'] and result['end_av_delta_ms']<50 and streams['video']['max_gap_s']<=.041 and streams['audio']['max_gap_s']<=.023
    save('result.json',result);save('samples.json',samples);save('heartbeat.json',{'status':'finished','pass':result['pass']});print(json.dumps(result),flush=True)
except Exception as exc:
    save('error.json',{'status':'failed','error':str(exc),'elapsed_s':round(time.monotonic()-t0,2)});print(str(exc),flush=True);raise
finally:
    for p in (tx,rx):
        if p and p.poll() is None:
            p.terminate()
            try:p.wait(5)
            except s.TimeoutExpired:p.kill();p.wait()
