from __future__ import annotations

import json

import httpx
import pytest

from trend_publisher.generator import ContentGenerator


def test_generator_uses_json_and_appends_source(settings, news):
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "title": "模型标题",
                                    "body": "只写已提供事实。",
                                    "tags": ["AI", "科技"],
                                }
                            )
                        }
                    }
                ]
            },
        )

    generator = ContentGenerator(settings, httpx.Client(transport=httpx.MockTransport(handler)))
    result = generator.generate(news, "xiaohongshu")
    assert result.title == "模型标题"
    assert result.tags == ("AI", "科技")
    assert "来源：NewsNow/test" in result.body
    assert "原文：https://example.com/story/1" in result.body
    assert captured["response_format"] == {"type": "json_object"}
    assert captured["model"] == "test-model"
    generator.close()


def test_generator_rejects_overlong_title(settings, news):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {"title": "长" * 21, "body": "正文", "tags": ["一", "二"]}
                            )
                        }
                    }
                ]
            },
        )

    generator = ContentGenerator(settings, httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(ValueError, match="超过20字"):
        generator.generate(news, "xiaohongshu")
    generator.close()


def test_generator_requires_credentials(settings, news):
    from dataclasses import replace

    generator = ContentGenerator(replace(settings, llm_api_key="", llm_model=""))
    with pytest.raises(ValueError, match="TP_LLM_API_KEY"):
        generator.generate(news, "douyin")
    generator.close()
