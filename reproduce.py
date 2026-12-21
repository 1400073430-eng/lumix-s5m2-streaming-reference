#!/usr/bin/env python3
"""Reproduce independent synthetic media tests locally; no camera or firmware needed."""
from __future__ import annotations
import argparse, importlib.metadata, json, math, platform, shutil, subprocess, sys, tempfile, time
from fractions import Fraction
from pathlib import Path
from stream_reference import PROFILES, make_command
from input_adapter import inspect_inputs, encode

HERE = Path(__file__).resolve().parent

def cmd(args, timeout=180):
    return subprocess.check_output(args, stderr=subprocess.PIPE, timeout=timeout, text=True)

def run(args, timeout=180):
    subprocess.run(args, check=True, timeout=timeout)

def environment():
    return {'python':platform.python_version(),'platform':platform.system(), 'ffmpeg':cmd(['ffmpeg','-version']).splitlines()[0],
            'ffprobe':cmd(['ffprobe','-version']).splitlines()[0], 'openssl':cmd(['openssl','version']).strip(),
            'Pillow':importlib.metadata.version('Pillow'),'psutil':importlib.metadata.version('psutil')}

def media(path):
    streams=json.loads(cmd(['ffprobe','-v','error','-count_frames','-show_streams','-of','json',str(path)]))['streams']
    v=next(s for s in streams if s['codec_type']=='video');a=next(s for s in streams if s['codec_type']=='audio')
    run(['ffmpeg','-nostdin','-v','error','-xerror','-i',str(path),'-f','null','-'])
    return {'width':v['width'],'height':v['height'],'fps':v['r_frame_rate'],'pixel_format':v['pix_fmt'],'video':v['codec_name'],'audio':a['codec_name'],
            'channels':a['channels'],'sample_rate':int(a['sample_rate']),'video_frames':int(v['nb_read_frames']),'audio_frames':int(a['nb_read_frames']),'decode_ok':True}

def matrix(root):
    rows=[]
    for name,p in PROFILES.items():
        print('matrix:',name,flush=True);out=root/(name+'.flv')
        args=make_command(name,'rtmp://127.0.0.1:1935/live/reference','usb',None,8)
        # Same supported encoder profile, but offline output instead of RTMP; no network dependency.
        args=[x for x in args if x!='-re'];ix=args.index('-progress');del args[ix:ix+2];args[-1]=str(out)
        t=time.monotonic();run(args);elapsed=time.monotonic()-t
        v=media(out);expected=math.ceil(Fraction(p['fps'])*8);mbps=out.stat().st_size*8/8/1e6
        v.update({'profile':name,'expected_video_frames':expected,'target_mbps':p['mbps'],'container_mbps':round(mbps,3),'encode_wall_s':round(elapsed,3)})
        v['pass']=(v['video_frames']==expected and v['audio_frames']>0 and (v['width'],v['height'])==(p['width'],p['height']) and Fraction(v['fps'])==Fraction(p['fps']) and v['video']=='h264' and v['audio']=='aac' and v['channels']==2 and v['pixel_format']=='yuv420p' and abs(mbps/p['mbps']-1)<=.15)
        rows.append(v);out.unlink()
        if not v['pass']:raise AssertionError(v)
    return rows

def raw_inputs(root):
    a=root/'audio.pcm';run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=2','-ac','2','-f','s16le',str(a)])
    rows=[];neg=[]
    for pixel in ('yuv420p','nv12','yuyv422'):
        print('raw input:',pixel,flush=True);v=root/(pixel+'.raw');o=root/(pixel+'.flv')
        run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','testsrc2=size=1280x720:rate=25:duration=2','-vf','format='+pixel,'-threads','1','-c:v','rawvideo','-f','rawvideo',str(v)])
        info=encode(v,a,o,1280,720,25,pixel);m=media(o);m.update({'input':pixel,'input_frames':info['frames']});m['pass']=m['video_frames']==50 and m['video']=='h264' and m['audio']=='aac' and m['channels']==2 and m['pixel_format']=='yuv420p'
        rows.append(m);o.unlink()
        assert m['pass'],m
    good=root/'yuv420p.raw';bad=root/'truncated.raw';bad.write_bytes(b'\0');short=root/'short.pcm';short.write_bytes(b'\0'*4)
    for name,inputs in [('truncated_video',(bad,a,1280,720,25,'yuv420p')),('odd_width',(good,a,1279,720,25,'yuv420p')),('unsupported_format',(good,a,1280,720,25,'unknown')),('audio_mismatch',(good,short,1280,720,25,'yuv420p'))]:
        try:inspect_inputs(*inputs)
        except ValueError:neg.append({'case':name,'rejected':True})
        else:raise AssertionError(name)
    return {'positive':rows,'negative':neg,'pass':True}

def child(root,script,files,result,timeout):
    directory=root/script.removesuffix('.py');directory.mkdir()
    for name in [script,*files]:shutil.copy2(HERE/name,directory/name)
    print('suite:',script,flush=True);subprocess.run([sys.executable,str(directory/script)],cwd=directory,timeout=timeout,check=True)
    data=json.loads((directory/result).read_text());assert data.get('pass') is True
    return data

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--suite',choices=['quick','full','timing','soak'],default='quick');p.add_argument('--output',type=Path,default=Path('reproduction-result.json'));args=p.parse_args()
    output=args.output.resolve()
    if output.exists():p.error('Output exists; choose another filename to preserve evidence.')
    if args.suite=='soak' and shutil.disk_usage(tempfile.gettempdir()).free<2_500_000_000:p.error('Soak requires at least 2.5 GB free temporary space.')
    result={'scope':'independent synthetic reference only, not a camera or firmware test','suite':args.suite,'environment':environment(),'pass':False}
    try:
        with tempfile.TemporaryDirectory(prefix='stream-reference-') as tmp:
            root=Path(tmp)
            if args.suite=='soak':result['soak']=child(root,'soak.py',[],'result.json',2450)
            elif args.suite=='timing':
                result['timing']=child(root,'test_timing.py',[],'timing-result.json',90)
                result['jitter']=child(root,'test_jitter.py',['stream_reference.py'],'jitter-result.json',100)
            else:
                result['raw_inputs']=raw_inputs(root)
                result['jpeg']=child(root,'test_jpeg_input.py',['jpeg_input.py'],'results.json',120)
                result['integration']=child(root,'integration_test.py',['stream_reference.py'],'test-results.json',180)
                if args.suite=='full':result['matrix']=matrix(root)
            result['pass']=True
    finally:
        output.write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n');print('Result:',output.name,'PASS' if result['pass'] else 'FAIL',flush=True)
    return 0
if __name__=='__main__':sys.exit(main())
