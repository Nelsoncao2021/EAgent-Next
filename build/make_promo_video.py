"""Generate a 9:16 vertical promo video for EAgent Next (Douyin / short-video ready).

Renders crisp Chinese typography and accurate attribution (YaoGaoChaoLe/EAgent, GPL-3.0)
frame by frame with Pillow, then encodes H.264 MP4 (+ soft ambient music) via ffmpeg.
"""
import math
import os
import struct
import subprocess
import wave

from PIL import Image, ImageDraw, ImageFont, ImageFilter

import imageio_ffmpeg

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OUT_MP4 = os.path.join(ROOT, "build", "EAgentNext_promo.mp4")
OUT_AUDIO = os.path.join(ROOT, "build", "_promo_bgm.wav")
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()

W, H = 1080, 1920
FPS = 24
DURATION = 22.0
TOTAL = int(FPS * DURATION)

FONT_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"
FONT_REG = r"C:\Windows\Fonts\msyh.ttc"
if not os.path.exists(FONT_BOLD):
    FONT_BOLD = r"C:\Windows\Fonts\Noto Sans SC Bold (TrueType).otf"
    FONT_REG = r"C:\Windows\Fonts\Noto Sans SC (TrueType).otf"

def font(size, bold=True):
    return ImageFont.truetype(FONT_BOLD if bold else FONT_REG, size)

# palette
BG_TOP = (9, 13, 30)
BG_BOT = (15, 25, 48)
ACCENT = (56, 189, 248)      # cyan
ACCENT2 = (129, 140, 248)    # indigo
GREEN = (52, 211, 153)
AMBER = (251, 191, 36)
WHITE = (245, 248, 255)
MUTED = (156, 173, 205)
CARD = (24, 34, 62)

def ease(t):
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3

def clamp01(x):
    return max(0.0, min(1.0, x))

def lerp(a, b, t):
    return a + (b - a) * t

# ------------------------------------------------------------------ static background
def make_bg():
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / H
        c = tuple(int(lerp(BG_TOP[i], BG_BOT[i], t)) for i in range(3))
        d.line([(0, y), (W, y)], fill=c)
    # soft glow blobs
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for cx, cy, r, col in [(220, 380, 460, (56, 189, 248, 42)),
                           (900, 1400, 520, (129, 140, 248, 38)),
                           (540, 980, 620, (52, 211, 153, 18))]:
        gd.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col)
    glow = glow.filter(ImageFilter.GaussianBlur(90))
    img = Image.alpha_composite(img.convert("RGBA"), glow)
    # subtle grid
    grid = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gr = ImageDraw.Draw(grid)
    for x in range(0, W, 90):
        gr.line([(x, 0), (x, H)], fill=(255, 255, 255, 8), width=1)
    for y in range(0, H, 90):
        gr.line([(0, y), (W, y)], fill=(255, 255, 255, 8), width=1)
    return Image.alpha_composite(img, grid).convert("RGB")

BG = make_bg()

def txt(d, xy, s, f, fill=WHITE, anchor=None, shadow=True):
    if shadow:
        d.text((xy[0] + 2, xy[1] + 3), s, font=f, fill=(0, 0, 0, 130), anchor=anchor)
    d.text(xy, s, font=f, fill=fill, anchor=anchor)

def rounded(d, box, r, fill, outline=None, width=2):
    d.rounded_rectangle(box, radius=r, fill=fill, outline=outline, width=width)

def badge(d, x, y, label, fg, bg, f=None):
    f = f or font(30, True)
    bbox = d.textbbox((0, 0), label, font=f)
    tw = bbox[2] - bbox[0]
    pad = 26
    rounded(d, [x, y, x + tw + pad * 2, y + 66], 33, bg, outline=(*fg, 120), width=2)
    d.text((x + pad, y + 12), label, font=f, fill=fg)
    return tw + pad * 2

def overlay_header(d, kicker):
    # logo mark + kicker
    rounded(d, [64, 84, 140, 160], 18, (56, 189, 248, 40), outline=(*ACCENT, 180), width=2)
    d.polygon([(108, 98), (84, 134), (104, 134), (98, 150), (126, 118), (106, 118), (118, 98)], fill=WHITE)
    d.text((162, 96), kicker, font=font(30, True), fill=MUTED)

def overlay_footer(d, idx, total, progress):
    # bottom progress bar
    bar_y = H - 90
    rounded(d, [64, bar_y, W - 64, bar_y + 10], 5, (255, 255, 255, 28))
    rounded(d, [64, bar_y, 64 + int((W - 128) * progress), bar_y + 10], 5, (*ACCENT, 255))
    d.text((64, H - 66), "EAgent Next v2.0  ·  GitHub 开源", font=font(26, False), fill=MUTED)
    d.text((W - 64, H - 66), "%d / %d" % (idx, total), font=font(26, True), fill=MUTED, anchor="ra")

def scene_cover(t):
    """0 - 3.6s"""
    img = BG.copy()
    d = ImageDraw.Draw(img, "RGBA")
    a = ease(t / 0.7)
    # hero badge (dynamic width)
    slide = int((1 - a) * 40)
    kicker = "0 Token · 本地执行 · CDP 驱动"
    kf = font(30, True)
    kb = d.textbbox((0, 0), kicker, font=kf)
    kw = kb[2] - kb[0]
    rounded(d, [64, 300 + slide, 64 + kw + 60, 366 + slide], 33, (56, 189, 248, 36), outline=(*ACCENT, 160), width=2)
    d.text((94, 314 + slide), kicker, font=kf, fill=ACCENT)
    # main title
    d.text((64, 430 + slide), "EAgent", font=font(128, True), fill=WHITE,
           stroke_width=0)
    # gradient accent text via two-tone
    d.text((64, 580 + slide), "Next", font=font(128, True), fill=ACCENT)
    d.text((430, 620 + slide), "v2.0", font=font(52, True), fill=ACCENT2)
    # tagline
    d.text((64, 790 + slide), "让网页版 AI", font=font(62, True), fill=WHITE)
    d.text((64, 872 + slide), "直接操控你的电脑", font=font(62, True), fill=ACCENT)
    # divider
    rounded(d, [64, 990, 220, 996], 3, (*ACCENT, 255))
    # feature pills
    a2 = ease((t - 0.6) / 0.8)
    if a2 > 0:
        d.text((64, 1040), "免费网页聊天模型 · 工具调用 · 审批可控", font=font(34, False),
               fill=(int(lerp(BG_BOT[0], MUTED[0], a2)), int(lerp(BG_BOT[1], MUTED[1], a2)), int(lerp(BG_BOT[2], MUTED[2], a2))))
    # big central card preview
    a3 = ease((t - 0.9) / 0.9)
    if a3 > 0:
        off = int((1 - a3) * 60)
        y0 = 1180 + off
        rounded(d, [64, y0, W - 64, y0 + 500], 34, (*CARD, int(230 * a3)), outline=(*ACCENT2, int(120 * a3)), width=2)
        d.text((104, y0 + 40), "AI 输出工具指令", font=font(38, True), fill=WHITE)
        d.text((104, y0 + 120), "EAgent_ps_识别头_完全保留本行注释", font=font(27, False), fill=GREEN)
        d.text((104, y0 + 175), "Write-Output 'Hello EAgent'", font=font(30, True), fill=AMBER)
        d.text((104, y0 + 260), "本地审批后真实执行", font=font(38, True), fill=WHITE)
        rounded(d, [104, y0 + 340, 420, y0 + 420], 40, (*GREEN, int(230 * a3)))
        d.text((262, y0 + 380), "允许执行", font=font(32, True), fill=(8, 20, 32, 255), anchor="mm")
        rounded(d, [450, y0 + 340, 770, y0 + 420], 40, (255, 255, 255, int(30 * a3)), outline=(*MUTED, int(120 * a3)), width=2)
        d.text((610, y0 + 380), "拒绝并停止", font=font(32, True), fill=MUTED, anchor="mm")
    overlay_footer(d, 1, 6, t / 3.6)
    return img

def scene_features(t):
    """3.6 - 8.0s"""
    img = BG.copy()
    d = ImageDraw.Draw(img, "RGBA")
    overlay_header(d, "核心能力 / CORE FEATURES")
    d.text((64, 220), "不止聊天，", font=font(70, True), fill=WHITE)
    d.text((64, 312), "直接动手干活", font=font(70, True), fill=ACCENT)
    items = [
        ("01", "PowerShell 本地执行", "UTF-8 无乱码 · 逐条审批 · 进程树随时终止", ACCENT),
        ("02", "截图与键鼠模拟", "自动隐藏自身窗口 · 屏幕识别与点击输入", GREEN),
        ("03", "文件上传与目录比对", "附件注入 · 快照 + SHA1 差异报告", ACCENT2),
        ("04", "历史会话与技能包", "本地存储 · 28 个内置技能 · 导出 Markdown", AMBER),
    ]
    y = 470
    for i, (ico, title, desc, col) in enumerate(items):
        a = ease((t - 0.25 - i * 0.42) / 0.55)
        off = int((1 - a) * 70)
        yy = y + i * 265 + off
        if a <= 0:
            continue
        col_a = (*col, int(255 * a))
        rounded(d, [64, yy, W - 64, yy + 225], 30, (*CARD, int(230 * a)), outline=(*col, int(110 * a)), width=2)
        rounded(d, [96, yy + 42, 196, yy + 142], 24, (*col, int(45 * a)), outline=(*col, int(160 * a)), width=2)
        d.text((146, yy + 92), ico, font=font(48, True), fill=col_a, anchor="mm")
        d.text((230, yy + 46), title, font=font(42, True), fill=(*WHITE, int(255 * a)))
        d.text((230, yy + 122), desc, font=font(28, False), fill=(*MUTED, int(255 * a)))
    overlay_footer(d, 2, 6, clamp01(t / 4.4))
    return img

def scene_platforms(t):
    """8.0 - 12.2s"""
    img = BG.copy()
    d = ImageDraw.Draw(img, "RGBA")
    overlay_header(d, "多模型 / MULTI-PLATFORM")
    d.text((64, 220), "一个工具，", font=font(70, True), fill=WHITE)
    d.text((64, 312), "驱动所有网页模型", font=font(70, True), fill=ACCENT2)
    d.text((64, 430), "免费网页聊天模型 + API 双引擎", font=font(34, False), fill=MUTED)
    names = ["DeepSeek", "ChatGPT", "Claude", "Gemini", "豆包", "Kimi", "元宝", "智谱清言", "+ 自定义平台"]
    cols = [ACCENT, GREEN, AMBER, ACCENT2, (244, 114, 182), (167, 139, 250), ACCENT, GREEN, MUTED]
    y = 540
    for i, (n, c) in enumerate(zip(names, cols)):
        a = ease((t - 0.15 - i * 0.13) / 0.45)
        if a <= 0:
            continue
        row, col_i = divmod(i, 2)
        x = 64 + col_i * 490
        yy = y + row * 210 + int((1 - a) * 40)
        rounded(d, [x, yy, x + 460, yy + 170], 30, (*CARD, int(235 * a)), outline=(*c, int(150 * a)), width=2)
        d.ellipse([x + 30, yy + 58, x + 74, yy + 102], fill=(*c, int(255 * a)))
        d.text((x + 100, yy + 56), n, font=font(42, True), fill=(*WHITE, int(255 * a)))
    overlay_footer(d, 3, 6, clamp01(t / 4.2))
    return img

def scene_market(t):
    """12.2 - 16.0s"""
    img = BG.copy()
    d = ImageDraw.Draw(img, "RGBA")
    overlay_header(d, "DSH 插件市场 / PLUGIN MARKET")
    d.text((64, 220), "接入 DSH 社区目录", font=font(66, True), fill=WHITE)
    d.text((64, 310), "17,000+ 插件随手装", font=font(66, True), fill=GREEN)
    # big number card
    a = ease(t / 0.6)
    rounded(d, [64, 460, W - 64, 700], 34, (*CARD, int(235 * a)), outline=(*GREEN, int(150 * a)), width=2)
    d.text((W // 2, 580), "17,371", font=font(120, True), fill=GREEN, anchor="mm")
    d.text((W // 2, 660), "社区插件 · 23 个分类", font=font(32, False), fill=MUTED, anchor="mm")
    items = [
        ("装成技能", "含 SKILL.md 一键装为本机技能，立即生效", ACCENT),
        ("复制 DSH 命令", "dsh plugin add <包名>，原生安装到 DSH", ACCENT2),
        ("交给 AI 安装", "读取 README 核实后，经审批逐步安装", AMBER),
    ]
    for i, (title, desc, c) in enumerate(items):
        aa = ease((t - 0.5 - i * 0.4) / 0.55)
        yy = 770 + i * 250 + int((1 - aa) * 50)
        if aa <= 0:
            continue
        rounded(d, [64, yy, W - 64, yy + 210], 30, (*CARD, int(230 * aa)), outline=(*c, int(140 * aa)), width=2)
        d.text((100, yy + 34), title, font=font(44, True), fill=(*c, int(255 * aa)))
        d.text((100, yy + 116), desc, font=font(29, False), fill=(*MUTED, int(255 * aa)))
    overlay_footer(d, 4, 6, clamp01(t / 3.8))
    return img

def scene_attribution(t):
    """16.0 - 19.8s  —  attribution highlight"""
    img = BG.copy()
    d = ImageDraw.Draw(img, "RGBA")
    overlay_header(d, "引用来源 / ATTRIBUTION")
    a = ease(t / 0.6)
    d.text((64, 230), "站在开源肩膀上", font=font(66, True), fill=WHITE)
    d.text((64, 322), "引用并二次优化", font=font(66, True), fill=AMBER)
    # quote card
    yy = 470 + int((1 - a) * 50)
    rounded(d, [64, yy, W - 64, yy + 960], 36, (*CARD, int(240 * a)), outline=(*AMBER, int(170 * a)), width=3)
    rounded(d, [110, yy + 50, 122, yy + 150], 6, (*AMBER, int(230 * a)))
    d.text((110, yy + 190), "基于开源项目", font=font(40, False), fill=(*MUTED, int(255 * a)))
    d.text((110, yy + 255), "YaoGaoChaoLe/EAgent", font=font(58, True), fill=(*WHITE, int(255 * a)))
    d.text((110, yy + 350), "2026-12-22 正式版 · GPL-3.0 协议", font=font(34, False), fill=(*AMBER, int(255 * a)))
    rounded(d, [110, yy + 440, W - 110, yy + 446], 3, (*AMBER, int(120 * a)))
    lines = [
        "完整保留原版 8 类工具识别头",
        "沿用原始提示词与内置技能包",
        "兼容旧版 config.ini 配置导入",
        "重写 UI / 后端并扩展多模型与插件市场",
    ]
    for i, ln in enumerate(lines):
        d.ellipse([110, yy + 505 + i * 90, 126, yy + 521 + i * 90], fill=(*AMBER, int(255 * a)))
        d.text((150, yy + 490 + i * 90), ln, font=font(34, False), fill=(*WHITE, int(255 * a)))
    rounded(d, [110, yy + 860, 700, yy + 926], 33, (40, 32, 14, int(235 * a)), outline=(*AMBER, int(180 * a)), width=2)
    d.text((142, yy + 876), "非原作者官方发布 · 仅供学习交流", font=font(28, True), fill=(*AMBER, int(255 * a)))
    overlay_footer(d, 5, 6, clamp01(t / 3.8))
    return img

def scene_outro(t):
    """19.8 - 22.0s"""
    img = BG.copy()
    d = ImageDraw.Draw(img, "RGBA")
    a = ease(t / 0.7)
    # glow ring
    rounded(d, [64, 420, W - 64, 1320], 44, (*CARD, int(240 * a)), outline=(*ACCENT, int(180 * a)), width=3)
    d.text((W // 2, 560), "开源地址", font=font(46, True), fill=MUTED, anchor="mm")
    d.text((W // 2, 690), "github.com/", font=font(52, False), fill=WHITE, anchor="mm")
    d.text((W // 2, 790), "Nelsoncao2021", font=font(64, True), fill=ACCENT, anchor="mm")
    d.text((W // 2, 890), "/EAgent-Next", font=font(64, True), fill=ACCENT2, anchor="mm")
    rounded(d, [240, 1000, W - 240, 1006], 3, (*ACCENT, int(120 * a)))
    d.text((W // 2, 1080), "欢迎 Star · 学习交流", font=font(42, True), fill=WHITE, anchor="mm")
    d.text((W // 2, 1180), "引用：YaoGaoChaoLe/EAgent (GPL-3.0)", font=font(30, False), fill=AMBER, anchor="mm")
    d.text((W // 2, 1260), "请合理设置延迟，遵守平台规则", font=font(28, False), fill=MUTED, anchor="mm")
    overlay_footer(d, 6, 6, clamp01(t / 2.2))
    return img

SCENES = [
    (0.0, 3.6, scene_cover),
    (3.6, 8.0, scene_features),
    (8.0, 12.2, scene_platforms),
    (12.2, 16.0, scene_market),
    (16.0, 19.8, scene_attribution),
    (19.8, 22.0, scene_outro),
]

def render():
    cmd = [FFMPEG, "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (W, H),
           "-r", str(FPS), "-i", "-", "-i", OUT_AUDIO,
           "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart", OUT_MP4]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    for n in range(TOTAL):
        t = n / FPS
        frame = None
        for start, end, fn in SCENES:
            if start <= t < end:
                frame = fn(t - start)
                break
        if frame is None:
            frame = scene_outro(t - 19.8)
        # cross-fade near scene boundaries (first 0.22s of each scene)
        for start, end, fn in SCENES:
            dt = t - start
            if 0 < dt < 0.25 and start > 0:
                prev_fn = SCENES[SCENES.index((start, end, fn)) - 1][2]
                prev = prev_fn(end - start - 0.0001)
                frame = Image.blend(prev, frame, ease(dt / 0.25))
                break
        if n == 18:
            frame.save(os.path.join(ROOT, "build", "promo_frame_preview.png"))
        proc.stdin.write(frame.convert("RGB").tobytes())
        if n % 48 == 0:
            print("frame %d/%d" % (n, TOTAL), flush=True)
    proc.stdin.close()
    err = proc.stderr.read().decode("utf-8", errors="replace")
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError("ffmpeg failed:\n" + err[-1500:])
    print("saved:", OUT_MP4, os.path.getsize(OUT_MP4), "bytes")

def make_bgm():
    """Soft ambient chord progression + gentle pulse, 22s, WAV."""
    sr = 22050
    n = int(sr * DURATION)
    chords = [(261.63, 329.63, 392.00, 493.88),  # Cmaj7
              (220.00, 261.63, 329.63, 392.00),  # Am7
              (174.61, 220.00, 261.63, 329.63),  # Fmaj7
              (196.00, 246.94, 293.66, 392.00)]  # G
    with wave.open(OUT_AUDIO, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        buf = bytearray()
        for i in range(n):
            t = i / sr
            ch = chords[int(t / 2.75) % 4]
            s = 0.0
            for k, f in enumerate(ch):
                s += math.sin(2 * math.pi * f * t) * (0.14 / (k + 1))
            # soft pulse
            beat = (t * 2.0) % 1.0
            pulse = math.exp(-beat * 7) * math.sin(2 * math.pi * 110 * t) * 0.10
            env = min(1.0, t / 1.0, (DURATION - t) / 1.5)
            val = int(max(-1, min(1, (s + pulse) * env * 0.65)) * 32767)
            buf += struct.pack("<h", val)
        wf.writeframes(buf)
    print("bgm:", OUT_AUDIO, os.path.getsize(OUT_AUDIO), "bytes")

if __name__ == "__main__":
    make_bgm()
    render()
