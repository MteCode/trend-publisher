from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from .config import Settings
from .models import PLATFORM_LABELS

WIDTH, HEIGHT = 1080, 1440
FONT_CANDIDATES = (
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
)


class CardRenderer:
    def __init__(self, settings: Settings):
        self.settings = settings

    def _font_path(self) -> Path:
        candidates = [self.settings.card_font_path] if self.settings.card_font_path else []
        candidates.extend(Path(path) for path in FONT_CANDIDATES)
        for path in candidates:
            if path.is_file():
                return path
        raise ValueError("未找到中文字体，请在 .env 配置 TP_CARD_FONT_PATH")

    def _font(self, size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
        path = self._font_path()
        if bold and "PingFang" in path.name:
            return ImageFont.truetype(str(path), size=size, index=2)
        return ImageFont.truetype(str(path), size=size)

    @staticmethod
    def _wrap(
        draw: ImageDraw.ImageDraw,
        text: str,
        font: ImageFont.FreeTypeFont,
        width: int,
    ) -> list[str]:
        lines: list[str] = []
        for paragraph in text.splitlines() or [""]:
            if not paragraph:
                lines.append("")
                continue
            line = ""
            for char in paragraph:
                candidate = line + char
                if line and draw.textlength(candidate, font=font) > width:
                    lines.append(line)
                    line = char
                else:
                    line = candidate
            if line:
                lines.append(line)
        return lines

    @staticmethod
    def _canvas() -> tuple[Image.Image, ImageDraw.ImageDraw]:
        image = Image.new("RGB", (WIDTH, HEIGHT), "#f4f1ea")
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((54, 54, WIDTH - 54, HEIGHT - 54), radius=36, fill="#fffdf8")
        draw.rectangle((54, 54, 70, HEIGHT - 54), fill="#e95d3f")
        return image, draw

    @staticmethod
    def _footer(draw: ImageDraw.ImageDraw, page: int, total: int) -> None:
        font = ImageFont.load_default(size=24)
        draw.text((880, 1320), f"{page} / {total}", fill="#7a766f", font=font)

    def render(self, draft: Any, output_dir: Path) -> list[str]:
        output_dir.mkdir(parents=True, exist_ok=True)
        for old in output_dir.glob("card-*.png"):
            old.unlink()
        probe = Image.new("RGB", (WIDTH, HEIGHT))
        draw = ImageDraw.Draw(probe)
        body_font = self._font(46)
        body_lines = self._wrap(draw, draft["body"], body_font, 880)
        pages = [body_lines[index : index + 12] for index in range(0, len(body_lines), 12)]
        if len(pages) > 7:
            raise ValueError("正文排版后超过7页，请缩短正文再生成图片")
        total = len(pages) + 2
        paths: list[str] = []

        image, draw = self._canvas()
        small = self._font(32)
        title_font = self._font(78, bold=True)
        draw.text(
            (112, 130),
            f"{PLATFORM_LABELS[draft['platform']]} · 新闻简报",
            fill="#e95d3f",
            font=small,
        )
        title_lines = self._wrap(draw, draft["title"], title_font, 850)
        y = 360
        for line in title_lines:
            draw.text((112, y), line, fill="#24231f", font=title_font)
            y += 110
        draw.line((112, y + 50, 920, y + 50), fill="#e95d3f", width=5)
        draw.text((112, y + 100), "基于所附来源整理 · 发布前请核验事实", fill="#65615a", font=small)
        self._footer(draw, 1, total)
        path = output_dir / "card-01.png"
        image.save(path, optimize=True)
        paths.append(str(path.resolve()))

        for index, lines in enumerate(pages, start=2):
            image, draw = self._canvas()
            draw.text((112, 110), draft["title"], fill="#24231f", font=self._font(38, bold=True))
            y = 225
            for line in lines:
                draw.text((112, y), line, fill="#34322e", font=body_font)
                y += 84
            self._footer(draw, index, total)
            path = output_dir / f"card-{index:02d}.png"
            image.save(path, optimize=True)
            paths.append(str(path.resolve()))

        image, draw = self._canvas()
        draw.text((112, 130), "信息来源", fill="#e95d3f", font=self._font(42, bold=True))
        source_lines = self._wrap(
            draw,
            f"{draft['news_source']}\n《{draft['news_title']}》\n\n{draft['news_url']}",
            self._font(38),
            850,
        )
        y = 300
        for line in source_lines:
            draw.text((112, y), line, fill="#34322e", font=self._font(38))
            y += 66
        draw.text((112, 1190), "请打开原文核对完整上下文与最新进展", fill="#65615a", font=small)
        self._footer(draw, total, total)
        path = output_dir / f"card-{total:02d}.png"
        image.save(path, optimize=True)
        paths.append(str(path.resolve()))
        return paths
