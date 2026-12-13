from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: Literal["tiny", "base", "small", "medium", "large-v3", "turbo"] = "small"
    language: Literal["auto", "th", "en", "mixed"] = "auto"
    device: Literal["auto", "cpu", "cuda", "cuda_low"] = "auto"
    enhancement: Literal["off", "analyze", "compare"] = "off"
    vad: bool = True
    words: bool = False
    silence: int = Field(500, ge=100, le=5000)
    threshold: float = Field(0.35, ge=0.16, le=0.95)
    beam: int = Field(5, ge=1, le=10)
    prompt: str = Field("", max_length=1000)
    hints: str = Field("", max_length=500)


class LinkPreview(BaseModel):
    url: str


class LinkImport(LinkPreview):
    options: Options


class YouTubeImport(LinkImport):
    permitted: bool = Field(strict=True)


class LinkList(BaseModel):
    links: list[str] = Field(min_length=1)


class LinkBatch(LinkList):
    options: Options
    permitted: bool = Field(default=False, strict=True)


class Preferences(BaseModel):
    defaults: Options = Options()
    log_days: int = Field(30, ge=0, le=3650)
    revision_days: int = Field(30, ge=0, le=3650)
    delete_history: bool = True


class Edit(BaseModel):
    version: int
    changes: dict[int, str]


class CaptionImport(LinkPreview):
    mode: Literal["smart", "captions"] = "smart"
    track: str = Field(min_length=1, max_length=128)
    permitted: bool = Field(strict=True)


class YouTubePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["smart", "captions", "local"]
    caption_language: Literal["original", "th", "en"] = "original"
    captions_permitted: bool = Field(default=False, strict=True)
    audio_permitted: bool = Field(default=False, strict=True)
    transcription: Options | None = None


class YouTubeBatch(LinkList):
    options: YouTubePlan
