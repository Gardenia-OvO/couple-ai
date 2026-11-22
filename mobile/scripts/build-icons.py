"""从 assets/icon-source.png 生成所有尺寸的图标。

跑法（需要 Pillow）：
    /Users/ahs/.ppt-master/venv/bin/python scripts/build-icons.py

生成三类：
  ① mipmap-*/ic_launcher.png       旧版启动图标（方形）
  ② mipmap-*/ic_launcher_round.png 旧版圆形图标（裁成圆）
  ③ mipmap-*/ic_launcher_foreground.png 自适应图标的前景层
     自适应图标会被系统裁成各种形状（圆、方、水滴…），所以前景要留边：
     内容只占画布中间约 62%，四周留白给系统裁切。
"""

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "assets" / "icon-source.png"
RES = ROOT / "android" / "app" / "src" / "main" / "res"

# Android 的密度倍率：1x / 1.5x / 2x / 3x / 4x
DENSITIES = {
    "mdpi": 1.0,
    "hdpi": 1.5,
    "xhdpi": 2.0,
    "xxhdpi": 3.0,
    "xxxhdpi": 4.0,
}

LEGACY_DP = 48       # 旧版图标 48dp
FOREGROUND_DP = 108  # 自适应图标前景层 108dp
INSET = 0.62         # 前景内容占画布的比例（给系统裁切留空间）


def resize(image: Image.Image, size: int) -> Image.Image:
    return image.resize((size, size), Image.LANCZOS)


def circular(image: Image.Image) -> Image.Image:
    """裁成圆：外面填透明，供「圆形图标」用。"""
    size = image.size[0]
    mask = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size * 4, size * 4), fill=255)
    mask = mask.resize((size, size), Image.LANCZOS)

    out = image.convert("RGBA")
    out.putalpha(mask)
    return out


def drop_white(image: Image.Image, threshold: int = 236) -> Image.Image:
    """把接近白的像素变透明。

    源图是「白底上的 logo」，而自适应图标的白色背景由 background 层提供。
    如果前景层也带着那块白底，装到手机上会看到「圆角白方片套在图标里」——
    两层白叠出来的边框。
    """
    rgba = np.array(image.convert("RGBA"))
    white = (
        (rgba[:, :, 0] > threshold)
        & (rgba[:, :, 1] > threshold)
        & (rgba[:, :, 2] > threshold)
    )
    rgba[:, :, 3] = np.where(white, 0, rgba[:, :, 3])
    return Image.fromarray(rgba)


def foreground(image: Image.Image, size: int) -> Image.Image:
    """自适应图标前景层：透明画布 + 居中的内容（白底已去掉）。"""
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    # 再去掉四周的透明边：只留 logo 本身，连源图那圈浅色描边一起裁掉
    logo = drop_white(image)
    box = logo.getbbox()
    if box:
        logo = logo.crop(box)

    inner = int(size * INSET)
    logo = resize(logo, inner)
    offset = (size - inner) // 2
    canvas.paste(logo, (offset, offset), logo)
    return canvas


def main() -> None:
    if not SOURCE.exists():
        raise SystemExit(f"找不到源图：{SOURCE}")

    source = Image.open(SOURCE).convert("RGB")
    print(f"源图 {source.size[0]}×{source.size[1]}")

    for density, scale in DENSITIES.items():
        target = RES / f"mipmap-{density}"
        target.mkdir(parents=True, exist_ok=True)

        legacy_px = round(LEGACY_DP * scale)
        resize(source, legacy_px).save(target / "ic_launcher.png")
        circular(resize(source, legacy_px)).save(target / "ic_launcher_round.png")

        foreground_px = round(FOREGROUND_DP * scale)
        foreground(source, foreground_px).save(target / "ic_launcher_foreground.png")

        print(f"  {density:8} 图标 {legacy_px}px  前景 {foreground_px}px")

    # 网页端也放一份（浏览器标签页 / iOS 主屏）
    public = ROOT / "public"
    public.mkdir(exist_ok=True)
    resize(source, 180).save(public / "apple-touch-icon.png")
    resize(source, 512).save(public / "icon-512.png")
    resize(source, 32).save(public / "favicon.png")
    print("网页图标：public/{favicon,apple-touch-icon,icon-512}.png")


if __name__ == "__main__":
    main()
