"""Loopback-only test fixture; uses synthetic audio/video and temporary test certificates."""
import json, os, signal, socket, ssl, subprocess as sp, tempfile, threading, time, select, sys
from pathlib import Path
from stream_reference import PROFILES,validate

HERE=Path(__file__).resolve().parent
MAIN=str(HERE/"stream_reference.py")
def ep():
    with socket.socket() as q:q.bind(("127.0.0.1",0));return q.getsockname()[1]
def receiver(port,path):
    return sp.Popen(["ffmpeg","-nostdin","-v","warning","-y","-listen","1","-i",f"rtmp://127.0.0.1:{port}/live/reference","-map","0","-c","copy","-f","flv",str(path)],stdout=sp.DEVNULL,stderr=sp.DEVNULL)
def sender(port,*,tls=False,ca=None,seconds=6):
    cmd=[sys.executable,MAIN,"--profile","pal-fhd25-6m","--duration",str(seconds),"--attempts","3","--url",f"{'rtmps' if tls else 'rtmp'}://127.0.0.1:{port}/live/reference"]
    if ca:cmd+=["--ca-file",str(ca)]
    return sp.Popen(cmd,stdout=sp.PIPE,stderr=sp.PIPE,text=True)
def end(p):
    if p and p.poll() is None:
        p.send_signal(signal.SIGINT)
        try:p.wait(5)
        except sp.TimeoutExpired:p.kill();p.wait(3)
def wait_media(p,path):
    for _ in range(140):
        if path.exists() and path.stat().st_size>=250000:return
        if p.poll() is not None:raise RuntimeError("receiver terminated early")
        time.sleep(.1)
    raise RuntimeError("media not observed")
def events(p,timeout=25):
    out,err=p.communicate(timeout=timeout)
    if p.returncode:raise RuntimeError(f"sender failed: {p.returncode} {err}")
    return [json.loads(x) for x in out.splitlines() if x.strip()]
def verify(path):
    a=json.loads(sp.check_output(["ffprobe","-v","error","-count_frames","-show_streams","-of","json",str(path)]))["streams"]
    v=next(x for x in a if x["codec_type"]=="video"); au=next(x for x in a if x["codec_type"]=="audio")
    sp.run(["ffmpeg","-v","error","-xerror","-i",str(path),"-f","null","-"],check=True)
    result={"video_frames":int(v["nb_read_frames"]),"audio_frames":int(au["nb_read_frames"]),"width":v["width"],"height":v["height"],"fps":v["r_frame_rate"],"video":v["codec_name"],"audio":au["codec_name"],"channels":au["channels"]}
    assert result["video_frames"]>0 and result["audio_frames"]>0 and (result["width"],result["height"])==(1920,1080)
    assert result["fps"]=="25/1" and result["channels"]==2 and result["video"]=="h264" and result["audio"]=="aac"
    return result
def negatives():
    tests=[("pal-4k25-12.5m","rtmp://127.0.0.1:1234/a","wifi",None),
           ("pal-fhd50-16m","rtmps://127.0.0.1:1234/a","wifi",None),
           ("pal-fhd25-6m","rtmps://127.0.0.1:1234/a","usb",None),
           ("pal-fhd25-6m","rtmp://example.org:1234/a","usb",None)]
    for case in tests:
        try:validate(*case)
        except ValueError:continue
        raise AssertionError("invalid configuration accepted")
    return len(tests)
def tls_relay(ctx, listener, rawport, record):
    try:
        c,_=listener.accept()
        with c,ctx.wrap_socket(c,server_side=True) as tls,socket.create_connection(("127.0.0.1",rawport),timeout=5) as raw:
            record["TLS"]=tls.version();record["cipher"]=tls.cipher()[0]
            raw.settimeout(5);tls.settimeout(5)
            while True:
                ready,_,_=select.select([tls,raw],[],[],2)
                if tls.pending() and tls not in ready:ready.append(tls)
                for x in ready:
                    data=x.recv(65536)
                    if not data:return
                    (raw if x is tls else tls).sendall(data)
    except (OSError,ssl.SSLError) as exc:record["relay_closed"]=type(exc).__name__
    finally:listener.close()
def main():
    result={"scope":"independent local-only reference, not OEM device or native firmware","profile_count":len(PROFILES),"invalid_configs_rejected":negatives(),"tests":{}}
    assert len(PROFILES)==14
    with tempfile.TemporaryDirectory() as td:
        tmp=Path(td); p=ep()
        a=receiver(p,tmp/"normal.flv");time.sleep(.4);b=sender(p)
        try:
            e=events(b);assert a.wait(10)==0
            v=verify(tmp/"normal.flv");assert v["video_frames"]==150
            assert any(x["event"]=="finished" for x in e)
            result["tests"]["clean_session"]={"media":v,"events":e}
        finally:end(a);end(b)
        # Established session stops unexpectedly, controller successfully starts a new media session.
        p=ep();a=receiver(p,tmp/"before-loss.flv");time.sleep(.4);b=sender(p,seconds=8);c=None
        try:
            wait_media(a,tmp/"before-loss.flv");time.sleep(.5);end(a)
            time.sleep(.35);c=receiver(p,tmp/"after-loss.flv")
            wait_media(c,tmp/"after-loss.flv")
            e=events(b,timeout=30);assert c.wait(10)==0
            assert any(x["event"]=="retry_wait" for x in e)
            v=verify(tmp/"after-loss.flv");assert v["video_frames"]==200
            result["tests"]["automatic_recovery"]={"media":v,"events":e}
        finally:end(a);end(b);end(c)
        p=ep();a=receiver(p,tmp/"manual-stop.flv");time.sleep(.4);b=sender(p,seconds=30)
        try:
            wait_media(a,tmp/"manual-stop.flv");time.sleep(.5);b.send_signal(signal.SIGINT)
            e=events(b);a.wait(10);time.sleep(1)
            assert e[-1]["event"]=="stopped" and sum(x["event"]=="connecting" for x in e)==1
            v=verify(tmp/"manual-stop.flv")
            result["tests"]["manual_stop"]={"media":v,"events":e}
        finally:end(a);end(b)
        p=ep();b=sender(p,seconds=4)
        out,err=b.communicate(timeout=20);e=[json.loads(x) for x in out.splitlines()]
        assert b.returncode==1 and e[-1]["event"]=="failed" and sum(x["event"]=="connecting" for x in e)==3
        result["tests"]["bounded_failure"]={"events":e}
        # Private self-signed test certificate (temporary, not distributed); verified TLS receiver.
        crt=tmp/"cert.pem";key=tmp/"key.pem"
        sp.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN=127.0.0.1","-addext","subjectAltName=IP:127.0.0.1","-keyout",str(key),"-out",str(crt)],stdout=sp.DEVNULL,stderr=sp.DEVNULL,check=True)
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.minimum_version=ssl.TLSVersion.TLSv1_2;ctx.load_cert_chain(crt,key)
        raw=ep();l=socket.socket();l.bind(("127.0.0.1",0));l.listen(1);l.settimeout(10);port=l.getsockname()[1]; rec={}
        a=receiver(raw,tmp/"tls.flv");th=threading.Thread(target=tls_relay,args=(ctx,l,raw,rec));th.start();time.sleep(.4);b=sender(port,tls=True,ca=crt)
        try:
            e=events(b);th.join(10);assert a.wait(10)==0
            v=verify(tmp/"tls.flv");assert v["video_frames"]==150 and rec["TLS"] in ("TLSv1.2","TLSv1.3")
            result["tests"]["trusted_rtmps"]={"media":v,"tls":rec,"events":e}
        finally:end(a);end(b)
    result["pass"]=True
    (HERE/"test-results.json").write_text(json.dumps(result,indent=2))
    for name,obj in result["tests"].items():print(name,obj.get("media",{}),flush=True)
    print("PASS: profiles",result["profile_count"],"invalid config negatives",result["invalid_configs_rejected"],"integration scenarios",len(result["tests"]),flush=True)
if __name__=="__main__":main()
