"""Send every clip in out/ to the owner's Telegram with upload-ready title, description and hashtags."""
import html, json, os, subprocess, sys, time
from pathlib import Path
import requests

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT = os.environ["TELEGRAM_CHAT_ID"]
API = f"https://api.telegram.org/bot{TOKEN}"
LIMIT = 48 * 1024 * 1024  # bot upload limit is 50 MB


def msg(text):
    for attempt in range(5):
        try:
            r = requests.post(f"{API}/sendMessage", data={"chat_id": CHAT, "text": text[:4000], "disable_web_page_preview": "true"},
                              timeout=60)
            if r.ok:
                return
        except requests.RequestException:
            pass
        time.sleep(5 * (attempt + 1))


def shrink(path):
    if path.stat().st_size <= LIMIT:
        return path
    small = path.with_name(path.stem + "_tg.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(path), "-c:v", "libx264", "-crf", "26",
                    "-preset", "medium", "-c:a", "copy", "-movflags", "+faststart", str(small)], check=True)
    return small


from datetime import datetime, timedelta, timezone
IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime.now(IST)
# India Shorts/Reels peak windows (IST): lunch 12:30-2 PM, evening 7-10 PM
PEAKS = [(8, 0), (12, 30), (19, 0), (20, 30), (22, 0)]


def fmt(d):
    day = "Aaj" if d.date() == NOW.date() else "Kal" if d.date() == (NOW + timedelta(days=1)).date() else d.strftime("%d %b")
    return f"{day} {d.strftime('%I:%M %p').lstrip('0')}"


def age_line(pub):
    if not pub:
        return "", None
    d = datetime.fromisoformat(pub).astimezone(IST)
    h = (NOW - d).total_seconds() / 3600
    ago = f"{int(h * 60)} min" if h < 1 else f"{int(h)} ghante" if h < 48 else f"{int(h // 24)} din"
    return f"📅 Video: {d.strftime('%d %b, %I:%M %p')} ({ago} pehle)", h


def peak_slots(n, after, taken=()):
    cands = [(after + timedelta(days=d)).replace(hour=hh, minute=mm, second=0, microsecond=0)
             for d in range(4) for hh, mm in PEAKS]
    out = []
    for c in sorted(cands):
        if len(out) >= n:
            break
        if c > after + timedelta(minutes=20) and all(abs((c - o).total_seconds()) >= 90 * 60 for o in list(taken) + out):
            out.append(c)
    return out


def plan(meta):
    """Per clip: when to upload so it rides the news wave and peak hours, spaced so clips don't eat each other."""
    ages = [age_line(m.get("published", ""))[1] for m in meta]
    fresh = any(a is not None and a < 24 for a in ages)
    slots = []
    if fresh:
        if 7 <= NOW.hour < 23:
            slots.append((NOW + timedelta(minutes=10), "🔥 Turant upload karo, news abhi fresh hai"))
        else:  # raat mein log so rahe hote hain; subah 8 baje pehla slot
            t = NOW.replace(hour=8, minute=0, second=0, microsecond=0)
            slots.append((t if t > NOW else t + timedelta(days=1), "🔥 Subah pehla kaam, news fresh hai"))
    for s in peak_slots(len(meta) - len(slots), NOW, [t for t, _ in slots]):
        slots.append((s, "Peak time (zyada log online)"))
    return slots


meta = json.loads(Path("out/metadata.json").read_text())
meta.sort(key=lambda m: m.get("published", ""), reverse=True)  # freshest news first
if meta:
    src = sorted({m["source_title"] for m in meta})
    slots = plan(meta)
    lines = [f"🎬 {len(meta)} naye clips ready!"]
    for s in sorted({(m["source_title"], m.get("published", "")) for m in meta}):
        a = age_line(s[1])[0]
        lines.append(f"• {s[0][:120]}" + (f"\n  {a}" if a else ""))
    lines.append("\n⏰ Upload plan (har clip ka time uske saath bhi hai):")
    for i, (t, why) in enumerate(slots, 1):
        lines.append(f"#{i} → {fmt(t)} · {why}")
    lines.append("Tip: ek saath sab mat daalo, 1.5-2 ghante ka gap rakho. Pehle 30 min comments ka reply karo.")
    msg("\n".join(lines))
sent, failed = 0, []
for i, m in enumerate(meta, 1):
    e = html.escape
    # tap on <code> copies the title; the <pre> block has a one-tap Copy button (caption + hashtags together)
    when = f"⏰ Upload: <b>{e(fmt(slots[i - 1][0]))}</b> · {e(slots[i - 1][1])}\n"
    age = age_line(m.get("published", ""))[0]
    caption = (f"#{i} · {e(m['engine'])} · {e(m['style'])}\n{when}" + (f"{e(age)}\n" if age else "") + "\n"
               f"<b>Title</b> (tap to copy):\n<code>{e(m['title'])}</code>\n\n"
               f"<b>Caption + hashtags</b>:\n<pre>{e(m['description'])}\n\n{e(m['hashtags'])}</pre>")
    if len(caption) > 1024:
        caption = (f"{when}<code>{e(m['title'][:200])}</code>\n\n"
                   f"<pre>{e(m['description'][:500])}\n\n{e(m['hashtags'][:200])}</pre>")
    path = shrink(Path("out") / m["file"])
    for attempt in range(5):
        try:
            with open(path, "rb") as f:
                r = requests.post(f"{API}/sendVideo",
                                  data={"chat_id": CHAT, "caption": caption, "parse_mode": "HTML", "supports_streaming": "true",
                                        "width": 1080, "height": 1920},
                                  files={"video": f, **({"thumbnail": open(Path("out") / m["thumb"], "rb")} if m.get("thumb") and (Path("out") / m["thumb"]).exists() else {})},
                                  timeout=900)
            if r.ok:
                sent += 1
                cov = Path("out") / m.get("cover", "")
                if m.get("cover") and cov.exists():  # cover / thumbnail for YouTube & Facebook upload
                    try:
                        with open(cov, "rb") as c:
                            requests.post(f"{API}/sendPhoto", data={"chat_id": CHAT, "caption": f"🖼 #{i} ka thumbnail / cover"},
                                          files={"photo": c}, timeout=120)
                    except requests.RequestException:
                        pass
                break
            if r.status_code == 429:
                time.sleep(int(r.json().get("parameters", {}).get("retry_after", 30)) + 1); continue
        except requests.RequestException:
            pass
        time.sleep(15 * (attempt + 1))
    else:
        failed.append(m["file"])
    time.sleep(2)
print(f"sent {sent}/{len(meta)}")
if failed:
    msg("⚠️ Ye clips Telegram pe nahi gaye (backup Release mein hain): " + ", ".join(failed))
    sys.exit(1)
