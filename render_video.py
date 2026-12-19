import asyncio, html, json, math, random, re, subprocess
from pathlib import Path
from urllib.parse import quote
import edge_tts, requests
from PIL import Image, ImageDraw, ImageFont

W, H, FPS = 1080, 1920, 30
VOICE, RATE, TRANSITION = "en-US-AriaNeural", "+5%", 0.45
OUT, ASSETS, CLIPS = Path("output"), Path("output/assets"), Path("output/clips")
AI_ASSETS, AUDIO = Path("ai_assets"), Path("audio")
for folder in (OUT, ASSETS, CLIPS): folder.mkdir(parents=True, exist_ok=True)
S = requests.Session()
S.headers.update({"User-Agent":"BeyondTomorrowScienceVideo/2.0 educational project"})
CREDITS, SEEN = [], set()

def run(cmd):
    subprocess.run([str(x) for x in cmd], check=True)

def dur(path):
    r = subprocess.run(["ffprobe","-v","error","-show_entries","format=duration",
      "-of","default=noprint_wrappers=1:nokey=1",str(path)],capture_output=True,text=True,check=True)
    d = float(r.stdout.strip())
    if not math.isfinite(d) or d <= 0: raise RuntimeError(f"Invalid media duration: {path}")
    return d

def credit(kind, filename, source, creator, license_name, url, notes=""):
    if (kind,filename) in SEEN: return
    SEEN.add((kind,filename))
    CREDITS.append({"type":kind,"filename":str(filename),"source":source,"creator":creator,
                    "license":license_name,"source_url":url,"notes":notes})

def clean(v): return re.sub(r"<[^>]+>","",html.unescape(v or "")).strip()

def download(url, dest, limit=40000000):
    r = S.get(url,stream=True,timeout=(15,45)); r.raise_for_status()
    total=0
    with open(dest,"wb") as f:
        for chunk in r.iter_content(262144):
            if not chunk: continue
            total += len(chunk)
            if total > limit: raise ValueError("Asset too large")
            f.write(chunk)
    if not dest.exists() or dest.stat().st_size < 1000: raise ValueError("Empty asset")
    return dest

def font(size,bold=False):
    p = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    return ImageFont.truetype(p,size) if Path(p).exists() else ImageFont.load_default()

def nasa_video(query,n):
    try:
        r=S.get("https://images-api.nasa.gov/search",params={"q":query,"media_type":"video","page_size":8},timeout=25)
        r.raise_for_status()
        for item in r.json().get("collection",{}).get("items",[]):
            meta=(item.get("data") or [{}])[0]; href=item.get("href")
            if not href: continue
            listing=S.get(href,timeout=25); listing.raise_for_status()
            mp4=[u for u in listing.json() if isinstance(u,str) and u.lower().split("?")[0].endswith(".mp4") and "orig" not in u.lower()]
            for url in mp4[:4]:
                dest=ASSETS/f"nasa_scene_{n:02}.mp4"
                try:
                    download(url,dest); dur(dest)
                    nid=meta.get("nasa_id","unknown")
                    credit("NASA video",dest.name,"NASA Image and Video Library",meta.get("center","NASA"),
                      "NASA media; check item page for third-party restrictions",f"https://images.nasa.gov/details/{nid}")
                    return dest
                except Exception as e: print("NASA candidate skipped:",e)
    except Exception as e: print("NASA search failed:",e)
    return None

def commons_image(query,n):
    try:
        r=S.get("https://commons.wikimedia.org/w/api.php",params={
          "action":"query","format":"json","generator":"search","gsrnamespace":6,
          "gsrsearch":"filetype:bitmap "+query,"gsrlimit":12,"prop":"imageinfo",
          "iiprop":"url|extmetadata","iiurlwidth":1400},timeout=25)
        r.raise_for_status()
        for page in r.json().get("query",{}).get("pages",{}).values():
            info=(page.get("imageinfo") or [{}])[0]; meta=info.get("extmetadata",{})
            lic=clean((meta.get("LicenseShortName") or {}).get("value","")); low=lic.lower()
            allowed=("public domain" in low or "cc0" in low or
                     (low.startswith("cc by") and "nc" not in low and "nd" not in low))
            if not allowed: continue
            url=info.get("thumburl") or info.get("url")
            if not url: continue
            dest=ASSETS/f"commons_scene_{n:02}.jpg"
            try:
                download(url,dest,18000000)
                with Image.open(dest) as im: im.verify()
                title=page.get("title","")
                pageurl="https://commons.wikimedia.org/wiki/"+quote(title.replace(" ","_"))
                artist=clean((meta.get("Artist") or {}).get("value","Unknown"))
                licenseurl=clean((meta.get("LicenseUrl") or {}).get("value",""))
                credit("Wikimedia Commons image",dest.name,"Wikimedia Commons",artist,
                       f"{lic}; {licenseurl}",pageurl,"Check attribution/share-alike terms before publishing.")
                return dest
            except Exception as e: print("Commons candidate skipped:",e)
    except Exception as e: print("Wikimedia search failed:",e)
    return None

def original_graphic(scene,n):
    random.seed(n*7919)
    im=Image.new("RGB",(W,H)); px=im.load()
    for y in range(H):
        t=y/H; c=(3+int(4*t),9+int(15*t),24+int(35*t))
        for x in range(W): px[x,y]=c
    d=ImageDraw.Draw(im); cx,cy=W//2,650
    for i in range(9):
        r=100+i*48; d.ellipse((cx-r,cy-r,cx+r,cy+r),outline=(20,80+i*5,150+i*7),width=3)
    for _ in range(180):
        x,y=random.randrange(W),random.randrange(H); rr=random.choice((1,2,3))
        d.ellipse((x-rr,y-rr,x+rr,y+rr),fill=(90,160,230))
    for r in range(145,12,-5):
        d.ellipse((cx-r,cy-r,cx+r,cy+r),fill=(5,25+r//5,min(180,55+r)))
    d.text((65,95),"BEYOND TOMORROW",font=font(38,True),fill=(80,205,255))
    d.text((65,1190),(scene.get("caption") or "SCIENCE EXPLAINED").upper()[:48],font=font(48,True),fill="white")
    d.text((65,1270),"ORIGINAL SCIENCE GRAPHIC",font=font(25,True),fill=(100,190,255))
    path=ASSETS/f"original_scene_{n:02}.jpg"; im.save(path,quality=93)
    credit("Original programmatic graphic",path.name,"Beyond Tomorrow renderer","Beyond Tomorrow","Original generated graphic","Not applicable")
    return path

def get_visual(scene,n):
    ai=AI_ASSETS/f"scene_{n:02}.png"
    if ai.exists():
        with Image.open(ai) as im: im.verify()
        credit("User-supplied AI image",ai.name,"Repository ai_assets folder","User supplied",
               "Check AI provider terms","Not supplied")
        return ai,"image"
    query=" ".join(re.sub(r"[^A-Za-z0-9 ]"," ",scene.get("visual_direction","")+" "+scene.get("caption","")).split()[:9])
    print(f"Finding scene {n} visual:",query)
    v=nasa_video(query,n)
    if v: return v,"video"
    v=commons_image(query,n)
    if v: return v,"image"
    return original_graphic(scene,n),"image"

def caption(scene,n,total):
    im=Image.new("RGBA",(W,H),(0,0,0,0)); d=ImageDraw.Draw(im)
    d.rounded_rectangle((48,60,560,150),radius=24,fill=(2,10,28,205))
    d.text((75,82),"BEYOND TOMORROW",font=font(32,True),fill=(75,205,255,255))
    d.text((70,175),f"SCIENCE EXPLAINED | {n:02}/{total:02}",font=font(23,True),fill=(230,240,255,255))
    d.rounded_rectangle((42,1270,1038,1695),radius=38,fill=(2,8,24,218),outline=(45,155,245,235),width=4)
    text=(scene.get("caption") or "DISCOVER THE FUTURE").strip(); f=font(66,True)
    lines=[]; current=""
    for word in text.split():
        test=(current+" "+word).strip()
        if d.textbbox((0,0),test,font=f)[2] <= 875: current=test
        else:
            if current: lines.append(current)
            current=word
    if current: lines.append(current)
    y=1360
    for line in lines[:3]:
        box=d.textbbox((0,0),line,font=f); width=box[2]-box[0]
        d.text(((W-width)/2,y),line,font=f,fill=(255,255,255,255),stroke_width=2,stroke_fill=(0,0,0,255)); y+=88
    p=ASSETS/f"caption_{n:02}.png"; im.save(p); return p

async def voice(scene,n):
    p=ASSETS/f"voice_{n:02}.mp3"
    await edge_tts.Communicate(scene["narration"],voice=VOICE,rate=RATE).save(str(p))
    if not p.exists() or p.stat().st_size<1000: raise RuntimeError(f"Edge TTS failed for scene {n}")
    return p

def render_scene(visual,kind,audio,cap,n):
    out=CLIPS/f"scene_{n:02}.mp4"; seconds=dur(audio)+0.55
    src=["-stream_loop","-1","-i",str(visual)] if kind=="video" else ["-loop","1","-framerate",str(FPS),"-i",str(visual)]
    filt=("[0:v]fps=30,scale=1200:2134:force_original_aspect_ratio=increase,crop=1080:1920,"
      "zoompan=z='min(zoom+0.00055,1.10)':d=1:s=1080x1920:fps=30,setsar=1,"
      "eq=contrast=1.06:saturation=1.12,"
      "drawbox=x='mod(t*210,1250)-120':y=420:w=190:h=3:color=0x35BFFF@0.45:t=fill[bg];"
      "[2:v]format=rgba,fade=t=in:st=0:d=0.45:alpha=1[cap];[bg][cap]overlay=0:0:shortest=1[v]")
    cmd=["ffmpeg","-hide_banner","-loglevel","error","-y",*src,"-i",str(audio),
      "-loop","1","-framerate",str(FPS),"-i",str(cap)]
    sfx=AUDIO/"sfx"/f"scene_{n:02}.mp3"
    if sfx.exists() and sfx.stat().st_size>1000:
        cmd += ["-i",str(sfx)]
        filt += ";[1:a][3:a]volume=0.18,amix=inputs=2:duration=first:dropout_transition=1[a]"
        audio_map="[a]"
        credit("User-provided scene sound effect",sfx.name,"Repository audio/sfx folder","User supplied",
               "User must verify licence and YouTube monetization rights","See sound-effect provider/source")
    else:
        audio_map="1:a"
    cmd += ["-filter_complex",filt,"-map","[v]","-map",audio_map,"-t",str(seconds),"-r",str(FPS),
      "-c:v","libx264","-preset","veryfast","-crf","21","-pix_fmt","yuv420p",
      "-c:a","aac","-b:a","160k","-movflags","+faststart",str(out)]
    run(cmd)
    dur(out); return out

def assemble(clips):
    if not clips: raise RuntimeError("No scene clips were rendered")
    final=OUT/"beyond_tomorrow_short.mp4"
    if len(clips)==1:
        run(["ffmpeg","-y","-i",clips[0],"-c","copy",final]); return final
    durations=[dur(p) for p in clips]; trans=min(TRANSITION,min(durations)*0.20)
    cmd=["ffmpeg","-hide_banner","-loglevel","error","-y"]
    for p in clips: cmd += ["-i",str(p)]
    music=AUDIO/"background_music.mp3"; has_music=music.exists() and music.stat().st_size>1000
    if has_music:
        music_index=len(clips); cmd += ["-stream_loop","-1","-i",str(music)]
        credit("User-provided background music",music.name,"Repository audio folder","User supplied",
               "User must verify licence and YouTube monetization rights","See music provider/source")
    graph=[]
    for i in range(len(clips)):
        graph.append(f"[{i}:v]settb=AVTB,setpts=PTS-STARTPTS,fps=30,format=yuv420p[v{i}]")
        graph.append(f"[{i}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,asetpts=PTS-STARTPTS[a{i}]")
    vp="v0"; offset=durations[0]-trans
    for i in range(1,len(clips)):
        label=f"vx{i}"; graph.append(f"[{vp}][v{i}]xfade=transition=fade:duration={trans:.3f}:offset={offset:.3f}[{label}]")
        vp=label
        if i<len(clips)-1: offset += durations[i]-trans
    ap="a0"
    for i in range(1,len(clips)):
        label=f"ax{i}"; graph.append(f"[{ap}][a{i}]acrossfade=d={trans:.3f}:c1=tri:c2=tri[{label}]"); ap=label
    if has_music:
        graph.append(f"[{music_index}:a]aresample=48000,volume=0.10[music]")
        graph.append(f"[{ap}][music]amix=inputs=2:duration=first:dropout_transition=2,alimiter=limit=0.95[finala]")
        amap="[finala]"
    else: amap=f"[{ap}]"
    cmd += ["-filter_complex",";".join(graph),"-map",f"[{vp}]","-map",amap,
      "-c:v","libx264","-preset","veryfast","-crf","21","-pix_fmt","yuv420p",
      "-c:a","aac","-b:a","160k","-movflags","+faststart",str(final)]
    run(cmd); return final

def write_credits():
    (OUT/"asset_credits.json").write_text(json.dumps(CREDITS,indent=2,ensure_ascii=False),encoding="utf-8")
    lines=["BEYOND TOMORROW — ASSET CREDITS","="*55,"Check each source page and licence before publication.",""]
    if not CREDITS: lines.append("No external or supplied media assets were used.")
    for c in CREDITS:
        lines += [f"Type: {c['type']}",f"File: {c['filename']}",f"Source: {c['source']}",
          f"Creator: {c['creator']}",f"Licence: {c['license']}",f"Source URL: {c['source_url']}",
          f"Notes: {c['notes']}","-"*55]
    (OUT/"asset_credits.txt").write_text("\n".join(lines),encoding="utf-8")

async def main():
    sp=OUT/"script.json"
    if not sp.exists(): raise FileNotFoundError("output/script.json missing; run main.py first")
    data=json.loads(sp.read_text(encoding="utf-8")); scenes=data.get("scenes",[])
    if not scenes: raise ValueError("Script has no scenes")
    clips=[]
    for n,scene in enumerate(scenes,1):
        print(f"Rendering scene {n}/{len(scenes)}")
        a=await voice(scene,n); visual,kind=get_visual(scene,n); cap=caption(scene,n,len(scenes))
        clips.append(render_scene(visual,kind,a,cap,n))
    final=assemble(clips); write_credits()
    if not final.exists() or final.stat().st_size<50000: raise RuntimeError("Final MP4 missing or too small")
    seconds=dur(final)
    if seconds<10: raise RuntimeError(f"Final video too short: {seconds:.1f}s")
    print(f"SUCCESS: {final} ({seconds:.1f}s)")
    print("Credits:",OUT/"asset_credits.txt")

if __name__=="__main__": asyncio.run(main())
