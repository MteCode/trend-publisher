from __future__ import annotations

import os
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _path(value: str, *, base: Path) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else (base / path).resolve()


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    sources_file: Path
    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = ""
    llm_timeout_seconds: float = 90
    sau_command: tuple[str, ...] = ("sau",)
    sau_workdir: Optional[Path] = None
    publish_timeout_seconds: int = 600
    card_font_path: Optional[Path] = None
    host: str = "127.0.0.1"
    port: int = 8000

    @property
    def db_path(self) -> Path:
        return self.data_dir / "trend_publisher.db"

    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media"

    @classmethod
    def from_env(cls, root: Optional[Path] = None) -> "Settings":
        root = (root or PROJECT_ROOT).resolve()
        load_dotenv(root / ".env")
        data_dir = _path(os.getenv("TP_DATA_DIR", "data"), base=root)
        sources_file = _path(
            os.getenv("TP_SOURCES_FILE", "config/sources.json"), base=root
        )
        workdir = os.getenv("TP_SAU_WORKDIR", "").strip()
        font_path = os.getenv("TP_CARD_FONT_PATH", "").strip()
        return cls(
            data_dir=data_dir,
            sources_file=sources_file,
            llm_api_key=os.getenv("TP_LLM_API_KEY", "").strip(),
            llm_base_url=os.getenv("TP_LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
            llm_model=os.getenv("TP_LLM_MODEL", "").strip(),
            llm_timeout_seconds=float(os.getenv("TP_LLM_TIMEOUT_SECONDS", "90")),
            sau_command=tuple(shlex.split(os.getenv("TP_SAU_COMMAND", "sau"))),
            sau_workdir=_path(workdir, base=root) if workdir else None,
            publish_timeout_seconds=int(os.getenv("TP_PUBLISH_TIMEOUT_SECONDS", "600")),
            card_font_path=_path(font_path, base=root) if font_path else None,
            host=os.getenv("TP_HOST", "127.0.0.1"),
            port=int(os.getenv("TP_PORT", "8000")),
        )

    def ensure_directories(self) -> None:
        self.media_dir.mkdir(parents=True, exist_ok=True)
