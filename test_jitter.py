#!/usr/bin/env python3
"""Application-layer delay in a private loopback test; not packet loss or device behavior."""
import json, random, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path

HERE=Path(__file__).resolve().parent

def port():
    with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]

def relay(listener,backend,stats):
    rng=random.Random(20261221);schedule=[1_000_000,3_000_000];threads=[]
    try:
        c,_=listener.accept()
        with c,socket.create_connection(('127.0.0.1',backend),timeout=5) as raw:
            c.settimeout(20);raw.settimeout(20)
            def pipe(src,dst,delayed):
                try:
                    while True:
                        payload=src.recv(32768)
                        if not payload:break
                        if delayed:
                            time.sleep(rng.uniform(.001,.008));stats['delayed_chunks']+=1
                            stats['forwarded_bytes']+=len(payload)
                            if schedule and stats['forwarded_bytes']>=schedule[0]:
                                schedule.pop(0);time.sleep(.6);stats['pauses_s'].append(.6)
                        dst.sendall(payload)
                except OSError:pass
                finally:
                    try:dst.shutdown(socket.SHUT_WR)
                    except OSError:pass
            threads=[threading.Thread(target=pipe,args=(c,raw,True)),threading.Thread(target=pipe,args=(raw,c,False))]
            for t in threads:t.start()
            for t in threads:t.join(25)
    finally:listener.close()

def main():
    endpoint=port();listener=socket.socket();listener.bind(('127.0.0.1',0));listener.listen(1);listener.settimeout(15);front=listener.getsockname()[1]
    stats={'delayed_chunks':0,'forwarded_bytes':0,'pauses_s':[]};worker=threading.Thread(target=relay,args=(listener,endpoint,stats),daemon=True)
    with tempfile.TemporaryDirectory() as tmp:
        dest=Path(tmp)/'capture.flv';rx=subprocess.Popen(['ffmpeg','-nostdin','-v','error','-listen','1','-i',f'rtmp://127.0.0.1:{endpoint}/live/reference','-map','0','-c','copy','-f','flv',str(dest)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        worker.start();time.sleep(.5)
        try:
            tx=subprocess.run([sys.executable,str(HERE/'stream_reference.py'),'--profile','pal-fhd25-6m','--duration','10','--attempts','1','--url',f'rtmp://127.0.0.1:{front}/live/reference'],capture_output=True,text=True,timeout=35)
            rx.wait(timeout=20);worker.join(5)
            events=[json.loads(x) for x in tx.stdout.splitlines() if x.strip()]
            streams=json.loads(subprocess.check_output(['ffprobe','-v','error','-count_frames','-show_streams','-of','json',str(dest)],timeout=60))['streams']
            v=next(s for s in streams if s['codec_type']=='video');a=next(s for s in streams if s['codec_type']=='audio')
            decode=subprocess.run(['ffmpeg','-nostdin','-v','error','-xerror','-i',str(dest),'-f','null','-'],capture_output=True,timeout=60)
            result={'scope':'synthetic local application data forwarding with bounded delays and pauses; no packet loss/reordering or physical network','relay':stats,'video_frames':int(v['nb_read_frames']),'audio_frames':int(a['nb_read_frames']),'decode_ok':decode.returncode==0,'sender_exit':tx.returncode,'receiver_exit':rx.returncode,'events':events}
            result['pass']=(result['video_frames']==250 and result['audio_frames']>0 and result['decode_ok'] and tx.returncode==rx.returncode==0 and stats['pauses_s']==[.6,.6] and sum(x['event']=='connecting' for x in events)==1)
            p=Path('jitter-result.json');
            if p.exists():raise RuntimeError('result already exists')
            p.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2));return 0 if result['pass'] else 1
        finally:
            if rx.poll() is None:rx.terminate();rx.wait(timeout=5)
if __name__=='__main__':sys.exit(main())
