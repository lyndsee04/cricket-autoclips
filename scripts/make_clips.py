"""Turn each downloaded video into pro-edited vertical 9:16 clips with TWO clip-pickers.

Engine 1 "Gemini Pro": Gemini reads the transcript and picks the best moments.
Engine 2 "AutoClip":   github.com/zhouxiaoka/autoclip picks its own best moments
                       (same transcript, Gemini as its LLM).
Both engines' picks go through one renderer:
  - 1080x1920, speaker punch-in over blurred background, loudness normalised (-14 LUFS)
  - animated hook title (slide-in box), word-by-word pop captions with highlight,
    rotating font/colour styles, animated progress bar.
Every clip gets a Hinglish title, description and hashtags for YouTube/Facebook.
A failure in one engine never stops the other.
"""
import base64, json, os, re, subprocess, sys, time, traceback
from datetime import datetime, timezone
from pathlib import Path
import requests
sys.path.insert(0, str(Path(__file__).parent))
import visuals

KEY = os.environ["GEMINI_API_KEY"]
MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")
FALLBACK_MODELS = [MODEL, "gemini-flash-latest", "gemini-flash-lite-latest"]
WORK, OUT = Path("work"), Path("out")
OUT.mkdir(exist_ok=True)
CLIPS_PER_ENGINE = int(os.environ.get("CLIPS_PER_ENGINE", "3"))
ENGINES = os.environ.get("ENGINES", "gemini,autoclip").split(",")
# stop starting new work after this many minutes so finished clips still get sent before the job timeout
BUDGET_MIN = float(os.environ.get("CLIP_BUDGET_MINUTES", "85"))
T0 = time.time()


def media_duration(video):
    """Real length of the file (Gemini transcript timestamps can run past the end)."""
    try:
        return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                     str(video)], capture_output=True, text=True, timeout=60).stdout.strip() or 0)
    except Exception:
        return 0.0

# name, font, base colour, highlight colour, outline (ASS &HBBGGRR)
STYLES = [
    ("Bold Yellow", "Anton", "&H00FFFFFF", "&H0000E5FF", "&H00000000", "&H0000E5FF"),
    ("Neon Green", "Poppins Black", "&H00FFFFFF", "&H0066FF33", "&H00101010", "&H0066FF33"),
    ("Red Impact", "Bebas Neue", "&H00FFFFFF", "&H003B3BFF", "&H00000000", "&H003B3BFF"),
]


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def gemini(parts, json_out=False, temp=0.3):
    body = {"contents": [{"parts": parts}], "generationConfig": {"temperature": temp}}
    if json_out:
        body["generationConfig"]["responseMimeType"] = "application/json"
    last = None
    for model in dict.fromkeys(FALLBACK_MODELS):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        for attempt in range(4):
            try:
                r = requests.post(url, json=body, headers={"x-goog-api-key": KEY}, timeout=300)
            except requests.RequestException as e:
                last = e; time.sleep(15 * (attempt + 1)); continue
            if r.status_code == 404:
                last = r.text; break  # model retired: try next model
            if r.status_code in (429, 500, 502, 503, 504):
                last = r.text; time.sleep(20 * (attempt + 1)); continue
            r.raise_for_status()
            text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            text = re.sub(r"^```\w*\n|```\s*$", "", text.strip())
            if not json_out:
                return text
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                # sometimes valid JSON is followed by stray text: take the first JSON value
                try:
                    obj, _ = json.JSONDecoder().raw_decode(text)
                    return obj
                except json.JSONDecodeError as e:
                    # or the JSON is truncated: retry instead of failing the whole video
                    last = f"bad JSON: {e}: {text[-200:]}"
                    time.sleep(10 * (attempt + 1))
                    continue
    raise RuntimeError(f"Gemini failed: {str(last)[:300]}")


def tsec(v):
    """Gemini sometimes returns '2:3', '01:02.5' or an escaped '0\\\\.0' instead of seconds."""
    if isinstance(v, (int, float)):
        return float(v)
    v = str(v).strip().replace(",", ".").replace("\\", "")
    sec = 0.0
    for part in v.split(":"):
        part = "".join(ch for ch in part if ch.isdigit() or ch == ".")
        sec = sec * 60 + float(part or 0)
    return sec


def srt_time(s):
    h, m = divmod(int(s), 3600); m, sec = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{sec:02d},{int(round((s % 1) * 1000)):03d}"


def ass_time(s):
    s = max(0.0, s)
    h, m = divmod(int(s), 3600); m, sec = divmod(m, 60)
    return f"{h}:{m:02d}:{sec:02d}.{int((s % 1) * 100):02d}"


def transcribe(video):
    audio = video.with_suffix(".mp3")
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000",
                    "-b:a", "40k", str(audio)], check=True, timeout=600)
    b64 = base64.b64encode(audio.read_bytes()).decode()
    segs = gemini([
        {"inline_data": {"mime_type": "audio/mp3", "data": b64}},
        {"text": "Transcribe this cricket interview / press conference verbatim. Write Hindi speech in Roman script "
                 "(Hinglish), English as English. Return a JSON list of {\"start\": sec, \"end\": sec, \"text\": str}, "
                 "segments of at most 5 seconds, precise timestamps, no speaker labels."}], True, 0.1)
    for s_ in segs:
        s_["start"], s_["end"] = tsec(s_.get("start", 0)), tsec(s_.get("end", 0))
    segs = [s for s in segs if s.get("text", "").strip() and s["end"] > s["start"]]
    real = media_duration(video)
    if real and segs and segs[-1]["end"] > real * 1.05:
        # Gemini's clock drifted past the real end: rescale so captions and picks stay inside the video
        f = real / segs[-1]["end"]
        log(f"transcript ends at {segs[-1]['end']:.0f}s but video is {real:.0f}s; rescaling x{f:.3f}")
        for s_ in segs:
            s_["start"], s_["end"] = s_["start"] * f, s_["end"] * f
    srt = video.with_suffix(".srt")
    srt.write_text("\n".join(f"{i}\n{srt_time(float(s['start']))} --> {srt_time(float(s['end']))}\n{s['text'].strip()}\n"
                             for i, s in enumerate(segs, 1)), encoding="utf-8")
    return segs, srt


def words_timed(segs, start, end):
    """Spread each segment's words over its time, weighted by word length."""
    out = []
    for s in segs:
        a, b = float(s["start"]), float(s["end"])
        ws = s["text"].split()
        if not ws or b <= start or a >= end:
            continue
        total = sum(len(w) + 2 for w in ws)
        t = a
        for w in ws:
            d = (b - a) * (len(w) + 2) / total
            if t + d > start and t < end:
                out.append((max(t, start) - start, min(t + d, end) - start, w))
            t += d
    return out


def esc(t):
    return t.replace("\\", "").replace("{", "(").replace("}", ")")


def build_ass(segs, start, end, hook, style, path, hook_in_ass=True):
    name, font, base, hi, outline, bar = style
    dur = end - start
    # hook = big title on a solid colour box; dark text on light boxes so it always reads
    hook_txt = "&H00FFFFFF" if name == "Red Impact" else "&H00000000"
    hook_size = {"Anton": 130, "Bebas Neue": 150}.get(font, 108)
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},104,{base},{hi},{outline},&H90000000,0,0,0,0,100,100,2,0,1,7,4,5,50,50,0,1
Style: Hook,{font},{hook_size},{hook_txt},{hook_txt},{hi},&H80000000,0,0,0,0,100,100,1,0,3,22,0,8,60,60,150,1
Style: Tag,Poppins Black,34,&H00000000,&H00000000,{hi},&H00000000,0,0,0,0,100,100,3,0,3,10,0,8,0,0,95,1
"""
    ev = ["", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    # hook slides down and pops (no brand tag, per owner)
    if hook_in_ass:
      ev.append(f"Dialogue: 2,{ass_time(0)},{ass_time(dur)},Hook,,0,0,0,,"
              f"{{\\move(540,-160,540,175,0,380)\\an8\\fscx70\\fscy70\\t(0,380,\\fscx104\\fscy104)\\t(380,520,\\fscx100\\fscy100)}}"
              f"{esc(hook.upper())}")
    words = words_timed(segs, start, end)
    y = 1650
    for i in range(0, len(words), 3):  # 3-word groups, active word pops in highlight colour
        grp = words[i:i + 3]
        g_end = grp[-1][1] if i + 3 >= len(words) else words[i + 3][0]
        for j, (wa, wb, _) in enumerate(grp):
            seg_end = grp[j + 1][0] if j + 1 < len(grp) else g_end
            parts = []
            for k, (_, _, w) in enumerate(grp):
                w = esc(w.upper())
                if k == j:
                    parts.append(f"{{\\c{hi}\\fscx118\\fscy118\\t(0,90,\\fscx108\\fscy108)}}{w}{{\\c{base}\\fscx100\\fscy100}}")
                else:
                    parts.append(w)
            intro = "\\fscx80\\fscy80\\t(0,90,\\fscx100\\fscy100)" if j == 0 else ""
            ev.append(f"Dialogue: 1,{ass_time(wa)},{ass_time(max(seg_end, wa + 0.08))},Cap,,0,0,0,,"
                      f"{{\\an5\\pos(540,{y}){intro}}}{' '.join(parts)}")
    Path(path).write_text(head + "\n".join(ev) + "\n", encoding="utf-8")


def render(video, start, end, hook, style, ass, out, emoji=""):
    dur = end - start
    png = None
    try:  # hook as an image so it can carry a real colour emoji
        png = visuals.hook_png(hook, emoji, style, Path(ass).with_suffix(".hook.png"))
    except Exception as e:
        log(f"hook png failed, using text hook: {e}")
    build_ass(SEGS, start, end, visuals.strip_emoji(hook), style, ass, hook_in_ass=png is None)
    hk = (f"[1:v]format=rgba[hk];[{{v}}][hk]overlay=x=(W-w)/2:y='if(lt(t,0.35),-h+(95+h)*t/0.35,95)'[vh];") if png else ""
    bar = style[5].replace("&H00", "")
    bar_rgb = "0x" + bar[4:6] + bar[2:4] + bar[0:2]
    subs = f"subtitles={ass}:fontsdir={Path.home() / '.fonts'}"
    full = (f"[0:v]fps=30,setpts=PTS-STARTPTS,split[a][b];"
            f"[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=28:4,eq=brightness=-0.12[bg];"
            f"[b]scale=-2:1180,crop=1080:1180,"
            f"scale=w='trunc(1080*(1+0.07*t/{dur:.2f})/2)*2':h=-2:eval=frame,crop=1080:1180,setsar=1[fg];"
            f"[bg][fg]overlay=0:(H-h)/2-40[v1];"
            f"color=c={bar_rgb}:s=1080x14:r=30:d={dur + 1:.2f}[bar];"
            f"[v1][bar]overlay=x='-W+W*t/{dur:.2f}':y=H-14:shortest=1[v2];"
            + (hk.format(v="v2") + f"[vh]{subs}[v]" if png else f"[v2]{subs}[v]"))
    simple = (f"[0:v]fps=30,setpts=PTS-STARTPTS,split[a][b];"
              f"[a]scale=540:960:force_original_aspect_ratio=increase,crop=540:960,boxblur=14:2,scale=1080:1920,eq=brightness=-0.12[bg];"
              f"[b]scale=-2:1180,crop=1080:1180,setsar=1[fg];"
              f"[bg][fg]overlay=0:(H-h)/2-40[v1];"
              + (hk.format(v="v1") + f"[vh]{subs}[v]" if png else f"[v1]{subs}[v]"))
    nosub = simple.replace(f"{subs}[v]", "null[v]")
    extra = ["-i", str(png)] if png else []
    attempts = [(full, "medium", True, max(150, int(dur * 3))),
                (simple, "veryfast", False, max(180, int(dur * 6))),
                (nosub, "veryfast", False, max(120, int(dur * 4)))]
    last = None
    for i, (fc, preset, norm, tmo) in enumerate(attempts):
        af = "asetpts=PTS-STARTPTS,aresample=async=1:first_pts=0" + (",loudnorm=I=-14:TP=-1.5:LRA=11" if norm else "")
        try:
            subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-ss", f"{start:.2f}", "-to", f"{end:.2f}", "-i", str(video), *extra,
                            "-filter_complex", fc, "-map", "[v]", "-map", "0:a?", "-af", af,
                            "-c:v", "libx264", "-preset", preset, "-crf", "19", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)], check=True, timeout=tmo)
            if i:
                log(f"render used fallback attempt {i + 1}")
            return
        except Exception as e:
            last = e
            log(f"render attempt {i + 1} failed: {str(e)[-120:]}")
    raise last


def transcript_text(segs):
    return "\n".join(f"[{float(s['start']):.1f}-{float(s['end']):.1f}] {s['text']}" for s in segs)[:150000]


PACK = ("Write like a real Indian cricket fan-page admin, not like an AI. Casual, desi, emotional Hinglish in Roman script, "
        "the way people actually talk. Never use AI-sounding words (unleashed, epic, ultimate, insane, must watch, "
        "game-changer, journey, legendary moment, you won't believe), no colons in titles, no fake claims. "
        "For each clip also write: hook (2-5 word on-screen line that makes people stop scrolling, e.g. "
        "'Gill ne sach bol diya', 'Rohit bhai ka jawab', 'Ye line dil chhu gayi'; no emoji, no hashtag), "
        "emoji (exactly ONE emoji matching the mood, e.g. 🔥 😂 😳 🥹 💪 🏏 😤 ❤️), "
        "thumb (2-4 word thumbnail text, bold and curious, can differ from hook), "
        "title (YouTube Shorts title under 70 chars with the player's name, natural Hinglish, at most one emoji), "
        "description (2 short casual lines like a fan talking, end with one question that makes people comment), "
        "hashtags (7 hashtags as one string: #shorts #cricket #teamindia + player/match specific).")
VARY = ("Make every clip's hook and title feel different from the others: vary the opening words, tone and emoji.")


def picks_gemini(segs, source_title):
    return gemini([{"text": f"Video: {source_title}\nTranscript:\n{transcript_text(segs)}\n\n"
                            f"Pick up to {CLIPS_PER_ENGINE} self-contained, highly shareable moments (20-60 seconds) - as many as "
                            "are genuinely strong, never filler. Each must make sense without context and hit in the first 2 seconds "
                            "for YouTube Shorts / Facebook Reels: strong opinions, emotion, funny lines, praise, big reveals. "
                            "Start at the start of a sentence, end after a complete thought. " + PACK + VARY +
                            " Return JSON list of {start, end, hook, emoji, thumb, title, description, hashtags}."}], True)


def picks_autoclip(video, srt):
    env = dict(os.environ, AUTOCLIP_API_KEY=KEY, AUTOCLIP_DATA_DIR=str(WORK / "autoclip-data"))
    r = subprocess.run(["autoclip", "run", str(video), "--srt", str(srt), "--provider", "gemini", "--model", MODEL,
                        "--category", "speech", "--min-score", "0.5", "--no-db", "--json"],
                       capture_output=True, text=True, timeout=900, env=env)
    m = re.search(r"\{.*\}\s*$", r.stdout, re.S)
    if r.returncode != 0 or not m:
        raise RuntimeError(f"autoclip exit {r.returncode}: {(r.stdout + r.stderr)[-500:]}")
    data = json.loads(m.group(0))

    def sec(t):
        h, mi, s = t.replace(",", ".").split(":"); return int(h) * 3600 + int(mi) * 60 + float(s)
    clips = sorted(data.get("clips", []), key=lambda c: -float(c.get("score", 0)))[:CLIPS_PER_ENGINE]
    return [{"start": sec(c["start_time"]), "end": sec(c["end_time"]), "score": c.get("score")} for c in clips]


def add_copy(picks, segs, source_title):
    """AutoClip writes Chinese titles; get Hinglish hook/title/desc/hashtags from Gemini."""
    spans = [{"i": i, "text": " ".join(s["text"] for s in segs
                                       if float(s["end"]) > p["start"] and float(s["start"]) < p["end"])[:3000]}
             for i, p in enumerate(picks)]
    copy = gemini([{"text": f"Video: {source_title}\nClips (JSON): {json.dumps(spans, ensure_ascii=False)}\n\n" + PACK +
                            VARY + " Return JSON list of {i, hook, emoji, thumb, title, description, hashtags} in the same order."}], True)
    for c in copy:
        if 0 <= int(c.get("i", -1)) < len(picks):
            picks[int(c["i"])].update({k: c.get(k, "") for k in ("hook", "emoji", "thumb", "title", "description", "hashtags")})
    return picks


def overlap(a, b):
    inter = max(0.0, min(a["end"], b["end"]) - max(a["start"], b["start"]))
    return inter / max(1e-6, min(a["end"] - a["start"], b["end"] - b["start"]))


def main():
    global SEGS
    sources = json.loads((WORK / "sources.json").read_text())
    meta, errors, n = [], [], 0
    for src in sources:
        video = WORK / src["file"]
        try:
            SEGS, srt = transcribe(video)
        except Exception as e:
            errors.append(f"transcribe {src['source_url']}: {e}"); continue
        if (time.time() - T0) / 60 > BUDGET_MIN:
            errors.append(f"time budget hit, skipped {src['source_url']}"); continue
        log(f"transcribed {src['source_url']} ({len(SEGS)} segments, {(time.time() - T0) / 60:.1f} min)")
        real = media_duration(video)
        tend = float(SEGS[-1]["end"]) if SEGS else 0
        dur = min(real, tend) if real and tend else (real or tend)
        all_picks = []
        for engine in ENGINES:
            try:
                if engine == "gemini":
                    p = picks_gemini(SEGS, src["title"])
                elif engine == "autoclip":
                    p = add_copy(picks_autoclip(video, srt), SEGS, src["title"])
                else:
                    continue
                for x in p:
                    x["start"], x["end"] = tsec(x["start"]), min(tsec(x["end"]), dur)
                    if 12 <= x["end"] - x["start"] <= 95 and x["start"] < dur - 5 and x.get("hook") and \
                            all(overlap(x, y) < 0.6 for y in all_picks):
                        x["engine"] = engine; all_picks.append(x)
            except Exception as e:
                errors.append(f"{engine} on {src['source_url']}: {e}")
                log(traceback.format_exc())
        for p in all_picks:
            n += 1
            style = STYLES[(n - 1) % len(STYLES)]
            safe = re.sub(r"[^A-Za-z0-9]+", "_", p["hook"]).strip("_")[:40] or "clip"
            name = f"{n:02d}_{p['engine']}_{safe}.mp4"
            if (time.time() - T0) / 60 > BUDGET_MIN:
                errors.append(f"time budget hit, skipped render {name}"); continue
            try:
                t1 = time.time()
                emo = visuals.first_emoji(p.get("emoji", "")) or "🔥"
                p["hook"] = visuals.strip_emoji(p["hook"])
                render(video, p["start"], p["end"], p["hook"], style, WORK / f"c{n}.ass", OUT / name, emo)
                log(f"rendered {name} ({p['start']:.0f}-{p['end']:.0f}s) in {time.time() - t1:.0f}s")
            except Exception as e:
                errors.append(f"render {name}: {e}"); continue
            cover = thumb = ""
            try:  # cover image for YouTube/Facebook + Telegram preview
                c, sm = visuals.thumbnail(video, p["start"] + min(3.0, (p["end"] - p["start"]) / 3), p.get("thumb") or p["hook"],
                                          emo, style, OUT / name.replace(".mp4", "_cover.jpg"))
                cover, thumb = c.name, sm.name
            except Exception as e:
                log(f"thumbnail failed for {name}: {e}")
            meta.append({"file": name, "engine": "AutoClip" if p["engine"] == "autoclip" else "Gemini Pro",
                         "style": style[0], "hook": p["hook"], "emoji": emo, "cover": cover, "thumb": thumb, "title": p.get("title", p["hook"]),
                         "description": p.get("description", ""), "hashtags": p.get("hashtags", ""),
                         "source_url": src["source_url"], "source_title": src["title"], "published": src.get("published", ""),
                         "start": p["start"], "end": p["end"], "model": MODEL,
                         "made_at": datetime.now(timezone.utc).isoformat()})
    (OUT / "metadata.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    (OUT / "errors.json").write_text(json.dumps(errors, indent=1, ensure_ascii=False))
    log(f"{len(meta)} clip(s) made, {len(errors)} error(s)")
    for e in errors:
        log("ERR", e)
    if sources and not meta:
        sys.exit(1)  # nothing produced -> failure alert fires


SEGS = []
if __name__ == "__main__":
    main()
