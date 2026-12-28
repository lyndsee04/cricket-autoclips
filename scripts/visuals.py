"""Hook title card (with a real colour emoji) and thumbnail/cover images, drawn with Pillow.

libass cannot draw colour emoji, so the on-screen hook is a transparent PNG
overlaid by ffmpeg. Emoji come from the Noto Color Emoji font when installed,
else from Twemoji PNGs (downloaded once and cached).
"""
import re, subprocess
from pathlib import Path
import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

FONTS = Path.home() / ".fonts"
FONT_FILES = {"Anton": "Anton-Regular.ttf", "Poppins Black": "Poppins-Black.ttf", "Bebas Neue": "BebasNeue-Regular.ttf"}
NOTO = [Path("/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf"), FONTS / "NotoColorEmoji.ttf"]
CACHE = Path("work/emoji"); CACHE.mkdir(parents=True, exist_ok=True)
EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]+")


def ass_rgb(c):
    """ASS &H00BBGGRR -> (r, g, b)."""
    h = c.replace("&H", "")[-6:]
    return int(h[4:6], 16), int(h[2:4], 16), int(h[0:2], 16)


def strip_emoji(t):
    return EMOJI_RE.sub("", t or "").strip()


def first_emoji(t):
    m = EMOJI_RE.search(t or "")
    return m.group(0) if m else ""


def emoji_img(e, size):
    if not e:
        return None
    for p in NOTO:
        if p.exists():
            try:
                f = ImageFont.truetype(str(p), 109)
                im = Image.new("RGBA", (160, 160))
                ImageDraw.Draw(im).text((10, 10), e, font=f, embedded_color=True)
                bb = im.getbbox()
                if bb:
                    return im.crop(bb).resize((size, size), Image.LANCZOS)
            except Exception:
                pass
    code = "-".join(f"{ord(c):x}" for c in e if ord(c) != 0xFE0F)
    path = CACHE / f"{code}.png"
    if not path.exists():
        for base in ("https://cdn.jsdelivr.net/gh/jdecked/twemoji@latest/assets/72x72/",
                     "https://cdn.jsdelivr.net/gh/twitter/twemoji@latest/assets/72x72/"):
            try:
                r = requests.get(base + code + ".png", timeout=20)
                if r.ok:
                    path.write_bytes(r.content); break
            except requests.RequestException:
                pass
    if not path.exists():
        return None
    return Image.open(path).convert("RGBA").resize((size, size), Image.LANCZOS)


def font(name, size):
    return ImageFont.truetype(str(FONTS / FONT_FILES.get(name, "Anton-Regular.ttf")), size)


def wrap(text, fname, start, max_w, max_lines=2, min_size=60):
    """Biggest font size where the text fits in max_lines lines of max_w."""
    words = text.split()
    for size in range(start, min_size - 1, -4):
        f = font(fname, size)
        lines, cur = [], ""
        for w in words:
            t = (cur + " " + w).strip()
            if f.getlength(t) <= max_w or not cur:
                cur = t
            else:
                lines.append(cur); cur = w
        lines.append(cur)
        if len(lines) <= max_lines and all(f.getlength(l) <= max_w for l in lines):
            return f, lines, size
    f = font(fname, min_size)
    return f, [text], min_size


def text_block(text, emoji, fname, size, max_w, fg, box, pad=(34, 18), tilt=0):
    """Rounded colour box with big text and the emoji after the last line."""
    f, lines, size = wrap(text, fname, size, max_w - int(size * 1.1))
    asc, desc = f.getmetrics()
    lh = asc + desc
    em = emoji_img(emoji, int(size * 0.95))
    widths = [f.getlength(l) for l in lines]
    if em:
        widths[-1] += em.width + 18
    w = int(max(widths) + pad[0] * 2)
    h = int(lh * len(lines) + pad[1] * 2 - (len(lines) - 1) * size * 0.12)
    im = Image.new("RGBA", (w + 40, h + 40))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((26, 30, w + 26, h + 30), radius=28, fill=(0, 0, 0, 120))  # soft shadow
    d.rounded_rectangle((18, 20, w + 18, h + 20), radius=28, fill=box + (255,))
    y = 20 + pad[1]
    for i, l in enumerate(lines):
        lw = widths[i]
        x = 18 + (w - lw) / 2
        d.text((x, y), l, font=f, fill=fg)
        if em and i == len(lines) - 1:
            im.alpha_composite(em, (int(x + f.getlength(l) + 18), int(y + (lh - em.height) / 2)))
        y += lh - size * 0.12
    if tilt:
        im = im.rotate(tilt, resample=Image.BICUBIC, expand=True)
    return im


def style_colors(style):
    name, fontname, base, hi = style[:4]
    box = ass_rgb(hi)
    fg = (255, 255, 255) if name == "Red Impact" else (0, 0, 0)
    return fontname, box, fg


def hook_png(hook, emoji, style, path):
    fontname, box, fg = style_colors(style)
    size = {"Anton": 128, "Bebas Neue": 150}.get(fontname, 104)
    im = text_block(strip_emoji(hook).upper(), emoji, fontname, size, 1000, fg, box, tilt=-2)
    im.save(path)
    return path


def thumbnail(video, t, title, emoji, style, path):
    """1080x1920 cover: sharp frame over its blurred self, big title in the lower third. Returns (cover, small)."""
    frame = Path(path).with_suffix(".frame.jpg")
    subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                    "-q:v", "2", str(frame)], check=True, timeout=120)
    fr = Image.open(frame).convert("RGB")
    bg = fr.copy()
    s = max(1080 / bg.width, 1920 / bg.height)
    bg = bg.resize((int(bg.width * s) + 1, int(bg.height * s) + 1)).crop((0, 0, 1080, 1920)).filter(ImageFilter.GaussianBlur(30))
    bg = Image.eval(bg, lambda v: int(v * 0.75))
    s = 1180 / fr.height
    fg_ = fr.resize((int(fr.width * s), 1180))
    left = max(0, (fg_.width - 1080) // 2)
    fg_ = fg_.crop((left, 0, left + 1080, 1180))
    cover = bg.convert("RGBA")
    cover.paste(fg_, (0, 330))
    fontname, box, fg = style_colors(style)
    block = text_block(strip_emoji(title).upper(), emoji, fontname, {"Bebas Neue": 170, "Anton": 140}.get(fontname, 112),
                       1010, fg, box, tilt=-3)
    if block.width > 1060:
        block = block.resize((1060, int(block.height * 1060 / block.width)))
    cover.alpha_composite(block, ((1080 - block.width) // 2, 1380 - block.height // 2))
    cover = cover.convert("RGB")
    cover.save(path, quality=92)
    small = Path(path).with_name(Path(path).stem + "_thumb.jpg")
    cover.resize((180, 320)).save(small, quality=85)
    frame.unlink(missing_ok=True)
    return Path(path), small
