from PIL import Image, ImageDraw, ImageFont
import os

S = 512
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
# vertical gradient background rounded square
grad = Image.new("RGBA", (S, S))
px = grad.load()
c1 = (79, 70, 229)   # indigo
c2 = (14, 165, 233)  # sky
for y in range(S):
    t = y / (S - 1)
    r = int(c1[0] + (c2[0] - c1[0]) * t)
    g = int(c1[1] + (c2[1] - c1[1]) * t)
    b = int(c1[2] + (c2[2] - c1[2]) * t)
    for x in range(S):
        px[x, y] = (r, g, b, 255)
mask = Image.new("L", (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle([16, 16, S - 16, S - 16], radius=110, fill=255)
img.paste(grad, (0, 0), mask)
d = ImageDraw.Draw(img)
# bolt shape
bolt = [(300, 70), (150, 290), (245, 290), (200, 442), (372, 215), (272, 215), (330, 70)]
d.polygon(bolt, fill=(255, 255, 255, 255))
# small accent dot
d.ellipse([88, 88, 128, 128], fill=(255, 255, 255, 190))
img.save(os.path.join(os.path.dirname(__file__), "..", "app", "resources", "app.ico"),
         sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
img.resize((256, 256), Image.LANCZOS).save(os.path.join(os.path.dirname(__file__), "icon_preview.png"))
print("icon ok")
