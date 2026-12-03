"""Makes a folder of pretend 'old photos' (drawn shapes, no real people) for trying the app and for the tests."""
import json, os, random, sys
from PIL import Image, ImageDraw, ImageFilter
out = sys.argv[1] if len(sys.argv) > 1 else "demo/photos"; random.seed(7)
def pic(path, w, h, tone, people, fade=0):
    im = Image.new("RGB", (w, h), tone); d = ImageDraw.Draw(im)
    for y in range(h):
        k = y / h; d.line([(0, y), (w, y)], fill=tuple(int(c * (1.08 - .45 * k)) for c in tone))
    d.rectangle([0, int(h * .68), w, h], fill=tuple(int(c * .55) for c in tone))
    d.polygon([(w * .08, h * .68), (w * .3, h * .32), (w * .52, h * .68)], fill=tuple(int(c * .7) for c in tone))
    for i in range(people):
        x = w * (i + 1) / (people + 1); s = min(w, h) * .11
        d.ellipse([x - s * .5, h * .46 - s, x + s * .5, h * .46], fill=(238, 214, 190))
        d.rounded_rectangle([x - s * .75, h * .46, x + s * .75, h * .86], radius=int(s * .3), fill=random.choice([(150, 60, 50), (60, 80, 130), (230, 225, 200), (70, 110, 80)]))
    im = im.filter(ImageFilter.GaussianBlur(1.2))
    if fade: im = Image.blend(im, Image.new("RGB", im.size, (214, 170, 160)), fade)
    b = Image.new("RGB", (w + 60, h + 60), (246, 242, 232)); b.paste(im, (30, 30))
    os.makedirs(os.path.dirname(path), exist_ok=True); b.save(path, quality=88)
specs = [("scan-001.jpg", 1500, 1000, (196, 170, 128), 3, 0), ("Grandma album 3/page-04.jpg", 1000, 1500, (150, 170, 190), 2, .25),
         ("Grandma album 3/page-05.jpg", 1200, 1200, (190, 150, 140), 4, .3), ("scan-002.jpg", 2000, 900, (170, 180, 140), 5, 0),
         ("scan-003.jpg", 1400, 1000, (200, 190, 160), 1, .2), ("scan-004.jpg", 1000, 1300, (160, 150, 170), 2, 0), ("scan-005.jpg", 1300, 1000, (180, 170, 150), 3, .15)]
for n, w, h, tone, p, f in specs: pic(os.path.join(out, n), w, h, tone, p, f)
print("made %d demo photos in %s" % (len(specs), out))
