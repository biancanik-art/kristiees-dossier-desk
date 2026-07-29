from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw


asset_dir = Path(__file__).resolve().parent / "assets"
asset_dir.mkdir(parents=True, exist_ok=True)
image = Image.new("RGBA", (256, 256), "#16354A")
draw = ImageDraw.Draw(image)
draw.rounded_rectangle((52, 30, 204, 226), radius=22, fill="white")
draw.rounded_rectangle((76, 70, 180, 88), radius=7, fill="#167D6A")
draw.rounded_rectangle((76, 110, 180, 128), radius=7, fill="#167D6A")
draw.rounded_rectangle((76, 150, 148, 168), radius=7, fill="#C46A1A")
draw.ellipse((156, 144, 198, 186), fill="#C46A1A")
draw.polygon([(177, 130), (188, 151), (166, 151)], fill="#C46A1A")
image.save(asset_dir / "DossierDesk.ico", format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
