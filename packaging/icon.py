"""Draw the planner's compass and route symbol at Windows icon sizes."""
import math

from PIL import Image, ImageDraw


def make_icon(path):
    art = Image.new("RGBA", (1024, 1024))
    pen = ImageDraw.Draw(art)
    ink, sea, gold = "#10171f", "#57f3c9", "#ffcb68"
    pen.rounded_rectangle((24, 24, 1000, 1000), 242, fill=ink, outline="#344e5a", width=28)
    pen.ellipse((154, 154, 870, 870), fill="#16303a", outline="#41616b", width=26)
    for i in range(4):
        a = i*math.pi/2
        pen.line([(512+r*math.cos(a), 512+r*math.sin(a)) for r in (319, 411)], fill=gold, width=38)
    pen.line([(291, 678), (432, 468), (623, 586), (756, 316)], fill=sea, width=61, joint="curve")
    for x, y, color in [(291, 678, gold), (432, 468, sea), (623, 586, sea)]:
        pen.ellipse((x-86, y-86, x+86, y+86), fill=color, outline=ink, width=14)
        pen.ellipse((x-26, y-26, x+26, y+26), fill=ink)
    pen.polygon([(793, 212), (780, 495), (700, 412), (577, 408)], fill=gold, outline=ink, width=13)
    art.save(path, format="ICO", sizes=[(n, n) for n in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
