"""Send every clip in out/ to the user's Telegram chat with its title as caption."""
import json, os, time
from pathlib import Path
import requests

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT = os.environ["TELEGRAM_CHAT_ID"]
API = f"https://api.telegram.org/bot{TOKEN}"

meta = json.loads(Path("out/metadata.json").read_text())
for m in meta:
    caption = f"🏏 {m['title']}\n\nSource: {m['source_url']}"[:1000]
    for attempt in range(4):
        with open(Path("out") / m["file"], "rb") as f:
            r = requests.post(f"{API}/sendVideo", data={"chat_id": CHAT, "caption": caption, "supports_streaming": "true"},
                              files={"video": f}, timeout=600)
        if r.ok:
            break
        time.sleep(15 * (attempt + 1))
    else:
        r.raise_for_status()
print(f"sent {len(meta)} clip(s)")
