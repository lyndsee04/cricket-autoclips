"""Send every clip in out/ to the owner's Telegram with upload-ready title, description and hashtags."""
import json, os, subprocess, sys, time
from pathlib import Path
import requests

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT = os.environ["TELEGRAM_CHAT_ID"]
API = f"https://api.telegram.org/bot{TOKEN}"
LIMIT = 48 * 1024 * 1024  # bot upload limit is 50 MB


def msg(text):
    requests.post(f"{API}/sendMessage", data={"chat_id": CHAT, "text": text[:4000], "disable_web_page_preview": "true"},
                  timeout=60)


def shrink(path):
    if path.stat().st_size <= LIMIT:
        return path
    small = path.with_name(path.stem + "_tg.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(path), "-c:v", "libx264", "-crf", "26",
                    "-preset", "medium", "-c:a", "copy", "-movflags", "+faststart", str(small)], check=True)
    return small


meta = json.loads(Path("out/metadata.json").read_text())
if meta:
    src = sorted({m["source_title"] for m in meta})
    msg(f"🎬 {len(meta)} naye clips ready!\nSource: " + " | ".join(src)[:500])
sent, failed = 0, []
for i, m in enumerate(meta, 1):
    caption = (f"#{i} [{m['engine']} · {m['style']}]\n\n"
               f"📌 {m['title']}\n\n{m['description']}\n\n{m['hashtags']}\n\n"
               f"Source: {m['source_url']}")[:1024]
    path = shrink(Path("out") / m["file"])
    for attempt in range(5):
        try:
            with open(path, "rb") as f:
                r = requests.post(f"{API}/sendVideo",
                                  data={"chat_id": CHAT, "caption": caption, "supports_streaming": "true",
                                        "width": 1080, "height": 1920},
                                  files={"video": f}, timeout=900)
            if r.ok:
                sent += 1; break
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
