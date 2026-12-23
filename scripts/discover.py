"""Find new India post-match interviews / press conferences on BCCI.tv and download them.

YouTube blocks downloads from CI servers; BCCI.tv serves Mux HLS streams whose
token is time-limited, so each video page is fetched fresh right before download.
"""
import json, os, re, subprocess, sys
from pathlib import Path
import requests

BASE = "https://www.bcci.tv"
LIST_PAGES = [f"{BASE}/latest-videos", f"{BASE}/videos"]
KEYWORDS = re.compile(r"press-conference|presser|interview|post-match|postmatch|speaks|reacts|"
                      r"gill|kohli|gambhir|rohit|captain|coach", re.I)
# short action clips (sixes, wickets, celebrations) have no speech -> skip, saves Gemini quota
SKIP = re.compile(r"-six-|-sixes|-four|fifty|-ton-|century|wicket|celebrat|highlights|-moment-|placement|"
                  r"fours-galore|in-no-time|cover-drive|catch|run-out|stumping|reigns|making-merry|leads-the-chase", re.I)
MIN_SECONDS = int(os.environ.get("MIN_VIDEO_SECONDS", "60"))
HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
SEEN = Path("state/seen.json")
WORK = Path("work"); WORK.mkdir(exist_ok=True)
MAX_NEW = int(os.environ.get("MAX_NEW_VIDEOS", "3"))
MAX_MINUTES = int(os.environ.get("MAX_VIDEO_MINUTES", "40"))


def get(url):
    r = requests.get(url, headers=HEADERS, timeout=60)
    r.raise_for_status()
    return r.text


def candidates():
    forced = os.environ.get("VIDEO_URL", "").strip()
    if forced:  # one or more URLs, comma/space separated
        return [u for u in re.split(r"[,\s]+", forced) if u]
    found = []
    for page in LIST_PAGES:
        try:
            html = get(page)
        except Exception as e:  # one list page failing is fine
            print(f"list page failed {page}: {e}", file=sys.stderr)
            continue
        for slug in re.findall(r'(?:https://www\.bcci\.tv)?/videos/([a-z0-9\-]+)', html):
            url = f"{BASE}/videos/{slug}"
            # any player/team talking video counts (interviews, pressers, features); action-only clips skipped
            if not SKIP.search(slug) and url not in found:
                found.append(url)
    return found


def stream_url(page_html):
    m = re.search(r'https://stream\.mux\.com/[A-Za-z0-9]+\.m3u8\?token=[A-Za-z0-9._\-]+', page_html)
    return m.group(0) if m else None


def published(html):
    """Video upload time in IST as ISO string ('' if not found)."""
    from datetime import datetime, timedelta, timezone
    ist = timezone(timedelta(hours=5, minutes=30))
    m = re.search(r'"uploadDate"\s*:\s*"([^"]+)"', html)
    if m:
        try:
            return datetime.fromisoformat(m.group(1).replace("Z", "+00:00")).astimezone(ist).isoformat()
        except ValueError:
            pass
    m = re.search(r"\b(\d{1,2} [A-Z][a-z]{2} 20\d\d), (\d{1,2}:\d\d [ap]m)", html)
    if m:
        try:
            return datetime.strptime(f"{m.group(1)} {m.group(2).upper()}", "%d %b %Y %I:%M %p").replace(tzinfo=ist).isoformat()
        except ValueError:
            pass
    return ""


def main():
    seen = json.loads(SEEN.read_text()) if SEEN.exists() else []
    new = 0
    meta = []
    for url in candidates():
        if (url in seen and not os.environ.get("VIDEO_URL", "").strip()) or new >= MAX_NEW:
            continue
        html = get(url)
        src = stream_url(html)
        if not src:
            print(f"no stream on {url}")
            seen.append(url)
            continue
        try:
            secs = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", src],
                                        capture_output=True, text=True, timeout=120).stdout.strip() or 0)
        except Exception:
            secs = 0
        if 0 < secs < MIN_SECONDS and not os.environ.get("VIDEO_URL"):
            print(f"too short ({secs:.0f}s), skipping {url}")
            seen.append(url)
            continue
        title_m = re.search(r"<title>(.*?)</title>", html, re.S)
        title = (title_m.group(1).strip() if title_m else url.rsplit("/", 1)[-1])[:150]
        out = WORK / f"src{new + 1}.mp4"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-t", str(MAX_MINUTES * 60),
                        "-i", src, "-c", "copy", str(out)], check=True)
        meta.append({"file": out.name, "title": title, "source_url": url, "published": published(html)})
        seen.append(url)
        new += 1
        print(f"downloaded {url}")
    SEEN.write_text(json.dumps(seen[-500:], indent=1))
    (WORK / "sources.json").write_text(json.dumps(meta, indent=1))
    print(f"{new} new video(s)")


if __name__ == "__main__":
    main()
