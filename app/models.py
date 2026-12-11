"""Strict schema for what Gemini must return."""
from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

Category = Literal["BOLLYWOOD", "HOLLYWOOD", "SOUTH", "OTT", "MUSIC", "EVENT", "SPORTS", "TV"]
CATEGORIES = ["BOLLYWOOD", "HOLLYWOOD", "SOUTH", "OTT", "MUSIC", "EVENT", "SPORTS", "TV"]
_CATEGORY_WORDS = [  # Gemini sometimes invents a category; map it instead of failing the whole draft
    ("SPORTS", ("SPORT", "CRICKET", "IPL", "FOOTBALL", "ATHLET", "OLYMPIC")),
    ("TV", ("TV", "TELEVISION", "REALITY", "SERIAL", "BIGG BOSS")),
    ("OTT", ("OTT", "STREAM", "WEB SERIES", "NETFLIX", "PRIME")),
    ("SOUTH", ("SOUTH", "TOLLYWOOD", "KOLLYWOOD", "MOLLYWOOD", "SANDALWOOD", "TAMIL", "TELUGU", "MALAYALAM", "KANNADA")),
    ("HOLLYWOOD", ("HOLLYWOOD", "INTERNATIONAL", "GLOBAL", "K-POP", "KPOP")),
    ("MUSIC", ("MUSIC", "SONG", "ALBUM", "CONCERT", "SINGER")),
    ("EVENT", ("EVENT", "AWARD", "WEDDING", "PARTY", "FESTIVAL", "RED CARPET", "FELICITATION", "CEREMONY")),
]


def normalise_category(v) -> str:
    s = str(v or "").strip().upper().replace("_", " ")
    if s in CATEGORIES:
        return s
    for cat, words in _CATEGORY_WORDS:
        if any(w in s for w in words):
            return cat
    return "BOLLYWOOD"  # the page's default (entertainment, celebrity, films, gossip…)


IG_MAX_HASHTAGS = 5  # Instagram's limit since Dec 2025 (posts and Reels; caption + comments)


def limit_hashtags(text: str, n: int = IG_MAX_HASHTAGS) -> str:
    """Keep the first n hashtags, drop the rest (and the extra spaces they leave)."""
    seen = 0

    def keep(m: re.Match) -> str:
        nonlocal seen
        seen += 1
        return m.group(0) if seen <= n else ""

    out = re.sub(r"#\w+", keep, text or "")
    out = re.sub(r"[ \t]{2,}", " ", out)
    return "\n".join(line.rstrip() for line in out.splitlines()).strip()


def _max_words(v: str, n: int, name: str) -> str:
    v = " ".join((v or "").split())
    if len(v.split()) > n:
        raise ValueError(f"{name} must be at most {n} words")
    return v


class Draft(BaseModel):
    category: Category
    status: Literal["confirmed", "rumour"]
    template: Literal["boxoffice", "announcement", "headline", "event"]
    theme: Literal["maroon_gold", "teal_navy", "neon", "festive"]
    kicker: str = Field(min_length=1)
    title: str = Field(min_length=1)
    stat_value: Optional[str] = None
    stat_label: Optional[str] = None
    ribbon_text: str = Field(min_length=1)
    headline: Optional[str] = None
    slides: list[str]
    instagram_caption: str
    facebook_caption: str
    image_prompt: str = Field(min_length=40)
    source_outlet: str = ""

    @field_validator("category", mode="before")
    @classmethod
    def _cat(cls, v):
        return normalise_category(v)

    @field_validator("kicker")
    @classmethod
    def _k(cls, v: str) -> str:
        return _max_words(v, 6, "kicker")

    @field_validator("title")
    @classmethod
    def _t(cls, v: str) -> str:
        return _max_words(v, 3, "title")

    @field_validator("ribbon_text")
    @classmethod
    def _r(cls, v: str) -> str:
        return _max_words(v, 6, "ribbon_text")

    @field_validator("headline")
    @classmethod
    def _h(cls, v: Optional[str]) -> Optional[str]:
        return _max_words(v, 12, "headline") if v else v

    @field_validator("slides")
    @classmethod
    def _s(cls, v: list[str]) -> list[str]:
        v = [" ".join(s.split()) for s in v if s and s.strip()]
        if not 2 <= len(v) <= 3:
            raise ValueError("slides must have 2 or 3 items")
        if any(len(s) > 220 for s in v):
            raise ValueError("each slide must be under 220 characters")
        return v

    @field_validator("instagram_caption")
    @classmethod
    def _ig(cls, v: str) -> str:
        if len(v) > 2200:
            raise ValueError("instagram_caption must be under 2200 characters")
        v = limit_hashtags(v)  # more than 5: keep the first 5 instead of failing the draft
        if not re.findall(r"#\w+", v):
            raise ValueError("instagram_caption needs 3-5 hashtags")
        if "source:" not in v.lower():
            raise ValueError("instagram_caption must include 'Source: <outlet>'")
        return v

    @field_validator("facebook_caption")
    @classmethod
    def _fb(cls, v: str) -> str:
        if "source:" not in v.lower():
            raise ValueError("facebook_caption must include 'Source: <outlet>'")
        if len(re.findall(r"#\w+", v)) > 6:
            raise ValueError("facebook_caption should have only a few hashtags (max 6)")
        return v

    @model_validator(mode="after")
    def _shape(self) -> "Draft":
        if self.template == "boxoffice" and not self.stat_value:
            raise ValueError("boxoffice template needs stat_value")
        if self.template == "headline" and not self.headline:
            raise ValueError("headline template needs headline")
        if self.status == "rumour":
            low = (self.instagram_caption + " " + self.facebook_caption).lower()
            if not any(w in low for w in ("reportedly", "buzz is", "rumour", "rumor", "reports suggest")):
                raise ValueError("rumour captions must say 'reportedly' or 'buzz is'")
        return self
