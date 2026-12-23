from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image

from trend_publisher.cards import CardRenderer


def test_card_renderer_outputs_platform_images(settings, database, news):
    font_path = next(
        (
            path
            for path in (
                Path("/System/Library/Fonts/STHeiti Light.ttc"),
                Path("/System/Library/Fonts/Hiragino Sans GB.ttc"),
                Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
                Path("C:/Windows/Fonts/msyh.ttc"),
            )
            if path.is_file()
        ),
        None,
    )
    if font_path is None:
        pytest.skip("当前系统没有测试字体")
    settings = replace(settings, card_font_path=font_path)
    draft = database.save_generated_draft(
        news["id"], "xiaohongshu", "图片卡片标题", "正文内容。" * 80, ["科技"], "test"
    )
    draft = database.get_draft(draft["id"])
    paths = CardRenderer(settings).render(draft, settings.media_dir / draft["id"])
    assert 3 <= len(paths) <= 9
    for path in paths:
        with Image.open(path) as image:
            assert image.size == (1080, 1440)
            assert image.mode == "RGB"
