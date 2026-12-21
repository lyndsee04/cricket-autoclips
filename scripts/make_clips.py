"""Turn each downloaded video into vertical 9:16 captioned clips using Gemini.

1. Gemini transcribes the audio to word-timed segments.
2. Gemini picks the best self-contained moments (30-75 s).
3. ffmpeg renders 1080x1920 with a blurred background, title card and bold captions.
"""
import base64, json, os, re, subprocess, time
from datetime import datetime, timezone
from pathlib import Path
import requests

KEY = os.environ["GEMINI_API_KEY"]
MODEL = os.environ.get("GEMINI_MODEL", "gemini-flash-latest")
WORK, OUT = Path("work"), Path("out")
OUT.mkdir(exist_ok=True)
CLIPS_PER_VIDEO = int(os.environ.get("CLIPS_PER_VIDEO", "3"))


def gemini(parts, json_out=False):
    body = {"contents": [{"parts": parts}], "generationConfig": {"temperature": 0.2}}
    if json_out:
        body["generationConfig"]["responseMimeType"] = "application/json"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
    for attempt in range(4):
        r = requests.post(url, json=body, headers={"x-goog-api-key": KEY}, timeout=300)
        if r.status_code in (429, 500, 503) and attempt < 3:
            time.sleep(20 * (attempt + 1)); continue
        r.raise_for_status()
        text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
        return re.sub(r"^```\w*\n|```\s*$", "", text.strip())


def ts(s):
    h, m = divmod(int(s), 3600); m, sec = divmod(m, 60)
    return f"{h}:{m:02d}:{sec:02d}.{int((s % 1) * 100):02d}"


def ass_file(segments, start, end, title, path):
    head = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Noto Sans,64,&H00FFFFFF,&H0000D7FF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,5,2,2,60,60,420,1
Style: Title,Noto Sans,58,&H0000D7FF,&H00FFFFFF,&H00000000,&HB0000000,1,0,0,0,100,100,0,0,3,0,0,8,60,60,180,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [f"Dialogue: 1,{ts(0)},{ts(end - start)},Title,,0,0,0,,{{\\fad(300,0)}}{title}"]
    for seg in segments:
        a, b = max(seg["start"], start), min(seg["end"], end)
        if b <= a:
            continue
        words = seg["text"].split()
        if not words:
            continue
        per = (b - a) / len(words)
        for i in range(0, len(words), 4):  # 4-word chunks, karaoke highlight per word
            chunk = words[i:i + 4]
            ca = a + i * per
            cb = min(b, ca + per * len(chunk))
            k = "".join(f"{{\\k{int(per * 100)}}}{w} " for w in chunk)
            lines.append(f"Dialogue: 0,{ts(ca - start)},{ts(cb - start)},Cap,,0,0,0,,{{\\fad(80,80)}}{k.strip()}")
    Path(path).write_text(head + "\n".join(lines) + "\n", encoding="utf-8")


def main():
    sources = json.loads((WORK / "sources.json").read_text())
    meta = []
    for src in sources:
        video = WORK / src["file"]
        audio = video.with_suffix(".mp3")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-vn", "-ac", "1", "-b:a", "48k", str(audio)], check=True)
        b64 = base64.b64encode(audio.read_bytes()).decode()
        segs = json.loads(gemini([
            {"inline_data": {"mime_type": "audio/mp3", "data": b64}},
            {"text": "Transcribe this cricket post-match interview/press conference verbatim, keeping each speaker's language "
                     "(Hindi in Roman script). Return JSON list of {start, end, text} with times in seconds, segments <= 6 s."}], True))
        picks = json.loads(gemini([{"text":
            f"Transcript segments (JSON): {json.dumps(segs)[:180000]}\n\nPick the {CLIPS_PER_VIDEO} best self-contained, "
            "share-worthy moments (30-75 seconds each) for YouTube Shorts / Reels. Return JSON list of "
            "{start, end, title} where title is a punchy 3-7 word hook."}], True))
        for n, p in enumerate(picks[:CLIPS_PER_VIDEO], 1):
            start, end = float(p["start"]), float(p["end"])
            safe = re.sub(r"[^A-Za-z0-9]+", "_", p["title"]).strip("_")[:40]
            name = f"{video.stem}_{n}_{safe}.mp4"
            ass = WORK / f"{video.stem}_{n}.ass"
            ass_file(segs, start, end, p["title"].replace(",", " "), ass)
            vf = ("[0:v]split[a][b];[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=30:5[bg];"
                  "[b]scale=1080:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,"
                  f"subtitles={ass}")
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(start), "-to", str(end), "-i", str(video),
                            "-filter_complex", vf, "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(OUT / name)], check=True)
            meta.append({"file": name, "title": p["title"], "source_url": src["source_url"], "source_title": src["title"],
                         "start": start, "end": end, "model": MODEL,
                         "made_at": datetime.now(timezone.utc).isoformat()})
    (OUT / "metadata.json").write_text(json.dumps(meta, indent=1, ensure_ascii=False))
    print(f"{len(meta)} clip(s) made")


if __name__ == "__main__":
    main()
