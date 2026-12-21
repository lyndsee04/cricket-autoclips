"""Morning brief: India's upcoming cricket fixtures & press events (Gemini + Google Search grounding) to Telegram."""
import os, time, requests
KEY, TOKEN, CHAT = os.environ["GEMINI_API_KEY"], os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"]
prompt = ("Aaj ki date se agle 7 din ka India cricket (men's aur women's) schedule batao: match, format, venue, "
          "IST time, aur koi press conference / team announcement ho to wo bhi. Short Hinglish bullet list, "
          "max 12 lines, sirf confirmed info. Agar koi match nahi hai to ek line mein bata do.")
body = {"contents": [{"parts": [{"text": prompt}]}], "tools": [{"google_search": {}}]}
text = None
for model in ("gemini-flash-latest", "gemini-flash-lite-latest"):
    for attempt in range(3):
        try:
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              json=body, headers={"x-goog-api-key": KEY}, timeout=120)
        except requests.RequestException:
            time.sleep(15 * (attempt + 1)); continue
        if r.status_code in (429, 500, 502, 503, 504):
            time.sleep(20 * (attempt + 1)); continue
        if r.ok:
            try:
                text = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"])
            except (ValueError, KeyError, IndexError):
                time.sleep(10 * (attempt + 1)); continue
            break
        break
    if text:
        break
if text:
    for attempt in range(5):
        try:
            if requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                             data={"chat_id": CHAT, "text": ("📅 India cricket — agle 7 din\n\n" + text)[:4000]},
                             timeout=60).ok:
                break
        except requests.RequestException:
            pass
        time.sleep(10 * (attempt + 1))
