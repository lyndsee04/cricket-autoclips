"""Morning brief: India's upcoming cricket fixtures & press events (Gemini + Google Search grounding) to Telegram."""
import os, requests
KEY, TOKEN, CHAT = os.environ["GEMINI_API_KEY"], os.environ["TELEGRAM_BOT_TOKEN"], os.environ["TELEGRAM_CHAT_ID"]
prompt = ("Aaj ki date se agle 7 din ka India cricket (men's aur women's) schedule batao: match, format, venue, "
          "IST time, aur koi press conference / team announcement ho to wo bhi. Short Hinglish bullet list, "
          "max 12 lines, sirf confirmed info. Agar koi match nahi hai to ek line mein bata do.")
body = {"contents": [{"parts": [{"text": prompt}]}], "tools": [{"google_search": {}}]}
text = None
for model in ("gemini-flash-latest", "gemini-flash-lite-latest"):
    r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                      json=body, headers={"x-goog-api-key": KEY}, timeout=120)
    if r.ok:
        text = "".join(p.get("text", "") for p in r.json()["candidates"][0]["content"]["parts"]); break
if text:
    requests.post(f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                  data={"chat_id": CHAT, "text": ("📅 India cricket — agle 7 din\n\n" + text)[:4000]}, timeout=60)
