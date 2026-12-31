"""Generate the original LLM desktop icon in Windows ICO sizes."""
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent
scale = 4
size = 256 * scale
image = Image.new("RGBA", (size, size))
draw = ImageDraw.Draw(image)

def box(coords):
    return tuple(round(value * scale) for value in coords)

draw.rounded_rectangle(box((8, 8, 248, 248)), radius=48 * scale,
                       fill="#092b23", outline="#2d7657", width=3 * scale)
for offset, color in ((0, "#4be895"), (54, "#b5ffd4")):
    points = [(57 + offset, 68), (77 + offset, 68), (77 + offset, 166),
              (108 + offset, 166), (108 + offset, 186), (57 + offset, 186)]
    draw.polygon([(x * scale, y * scale) for x, y in points], fill=color)
draw.rounded_rectangle(box((177, 68, 196, 87)), radius=4 * scale, fill="#4be895")
image = image.resize((256, 256), Image.Resampling.LANCZOS)
image.save(ROOT / "installer" / "llm.ico", sizes=[(16, 16), (24, 24), (32, 32),
           (48, 48), (64, 64), (128, 128), (256, 256)])
