import json, subprocess, tempfile, time, socket
from pathlib import Path
from PIL import Image, ImageDraw
from jpeg_input import checked_jpeg, collect, stream

def fixture(path,dim,count):
    path.mkdir()
    for i in range(count):
        im=Image.new('RGB',dim,(24,48,80)); d=ImageDraw.Draw(im)
        for k,c in enumerate(['#e53424','#31b74b','#324bc7','#eeeeee']):
            d.rectangle((k*dim[0]//4,dim[1]//4,(k+1)*dim[0]//4-1,dim[1]*3//4),fill=c)
        x=20+i*3;d.rectangle((x,20,x+35,55),fill='yellow');d.text((10,dim[1]-30),f'{i:06}',fill='white');im.save(path/f'{i:06d}.jpg',quality=90)

def port():
    with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]

def run(path,dim,fps,count):
    frames=path/'frames';fixture(frames,dim,count); out=path/'receiver.flv'
    url=f'rtmp://127.0.0.1:{port()}/live/reference'
    with (path/'receiver.log').open('w') as log:
        recv=subprocess.Popen(['ffmpeg','-hide_banner','-loglevel','error','-listen','1','-i',url,'-map','0','-c','copy','-f','flv',str(out)],stderr=log)
        try:
            time.sleep(.65); result=stream(frames,fps,url); recv.wait(timeout=15)
        finally:
            if recv.poll() is None:recv.kill();recv.wait()
    assert out.exists() and out.stat().st_size>0, 'receiver missing output'
    probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-count_frames','-show_streams','-of','json',str(out)]))['streams']
    v=next(x for x in probe if x['codec_type']=='video');a=next(x for x in probe if x['codec_type']=='audio')
    dec=subprocess.run(['ffmpeg','-v','error','-xerror','-i',str(out),'-f','null','-'],capture_output=True)
    packets=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_packets','-show_entries','packet=codec_type,pts_time','-of','json',str(out)]))['packets']
    ts=[float(x['pts_time']) for x in packets if x['codec_type']=='video']; gaps=[b-a for a,b in zip(ts,ts[1:])]
    # B-frames can cause PTS reordering in packet order; sort for display cadence.
    ts.sort();gaps=[b-a for a,b in zip(ts,ts[1:])]
    result.update({'decoded_video_frames':int(v['nb_read_frames']),'decoded_audio_frames':int(a['nb_read_frames']),'video_codec':v['codec_name'],'pixel_format':v['pix_fmt'],'color_range':v.get('color_range'),'audio_codec':a['codec_name'],'audio_channels':a['channels'],'decode_ok':dec.returncode==0,'max_display_pts_gap_s':round(max(gaps),6),'receiver_bytes':out.stat().st_size})
    result['pass']=result['decoded_video_frames']==count and result['decode_ok'] and v['codec_name']=='h264' and v['pix_fmt']=='yuv420p' and v.get('color_range','tv')=='tv' and a['codec_name']=='aac' and a['channels']==2 and max(gaps)<1/fps+.003 and (v['width'],v['height'])==(1280,720)
    assert result['pass'],result
    return result

def reject(name,fn):
    try:fn()
    except (ValueError,OSError,Image.DecompressionBombError,SyntaxError):return {'case':name,'rejected':True}
    raise AssertionError(name+' was not rejected')

with tempfile.TemporaryDirectory() as t:
    root=Path(t); cases=[]
    for i,(dim,fps,count) in enumerate([((640,480),25,100),((1280,720),25,100),((1920,1080),30,120)]):
        p=root/str(i);p.mkdir();cases.append(run(p,dim,fps,count))
    p=root/'invalid';fixture(p,(640,480),3)
    sample=(p/'000000.jpg').read_bytes()
    negatives=[reject('truncated JPEG',lambda:checked_jpeg(sample[:-8])),reject('non-JPEG',lambda:checked_jpeg(b'not an image')),reject('corrupt JPEG',lambda:checked_jpeg(b'\xff\xd8\x00\xff\xd9'))]
    negatives.append(reject('non-loopback destination',lambda:stream(p,25,'rtmp://example.invalid:1935/live/reference')))
    (p/'000001.jpg').unlink();negatives.append(reject('missing frame index',lambda:collect(p)))
    Image.new('RGB',(800,600)).save(p/'000001.jpg');negatives.append(reject('resolution change',lambda:collect(p)))
    results={'scope':'synthetic JPEG sequences and synthetic silence; no SDK DLL execution, no real camera, local loopback only','cases':cases,'negative_cases':negatives,'pass':all(x['pass'] for x in cases) and all(x['rejected'] for x in negatives)}
    Path('results.json').write_text(json.dumps(results,indent=2));print(json.dumps(results,indent=2))
