"""Gemini (free tier) drafting with strict JSON validation and our safety rules."""
from __future__ import annotations

import json
import logging
import re

from pydantic import ValidationError

import requests

from . import http, safety
from .config import now_ist
from .models import Draft

log = logging.getLogger("gemini")
BASE = "https://generativelanguage.googleapis.com/v1beta"

SYSTEM = """You write posts for "Oh I See Everyone" (@ohiseeeveryone), an English entertainment news page.
Tagline: Bollywood. Hollywood. South Cinema. Everything Celebrities.
Tone: fun, punchy, gossip-page energy, but NEVER mean, mocking or defamatory.

Hard rules:
- Rewrite everything in your own words. At most ONE short quote, with attribution.
- Both captions must end with a line "Source: <outlet name>" naming the outlet the facts come from.
- If status is "rumour": captions must say "reportedly" or "buzz is", never state it as fact.
- Box office: use ONLY figures that appear in the source text. If the figure is an estimate, say so and use
  ribbon_text like "DAY 1 • EARLY TRADE ESTIMATES". If sources differ, show a range like "₹5.5–6.15 CR".
  If the source has no clear figure, do NOT use the boxoffice template.
- Never speculate about deaths, health, arrests, crimes or pregnancies. Nothing about minors in a gossip context.
- kicker: max 6 words (e.g. "SHRADDHA KAPOOR'S NEW FILM"). title: max 3 words (the film or event name).
  ribbon_text: max 6 words. headline: max 12 words (only for template "headline").
- stat_value/stat_label only for boxoffice (e.g. "₹5.5–6.15 CR" / "INDIA NET"), else null.
- slides: 2 or 3 short carousel slides (1-3 sentences each, under 200 characters).
- instagram_caption: a hook line, 3-5 short lines, a question to drive comments, the Source line, then 3-5
  relevant hashtags (Instagram allows at most 5). Under 2,200 characters. Emojis welcome but not too many.
- facebook_caption: slightly longer and more explanatory, Source line, 2-5 hashtags.
- template: boxoffice (collections), announcement (trailer, release date, new film, casting),
  headline (general news and gossip), event (awards, weddings, parties, red carpet).
- theme: maroon_gold (default, traditional/drama), teal_navy (serious, thriller, OTT), neon (Hollywood,
  pop, music, nightlife), festive (festivals, weddings, celebrations).
- image_prompt: ALL LOWERCASE. A detailed cinematic ILLUSTRATED scene matching the story's mood (e.g. a
  classical dancer on a stage with drapes, diyas and dhols; a red carpet with spotlights; a neon city street).
  Warm cinematic lighting, bokeh, deep colours, movie-poster illustration. Generic stylised figures or
  silhouettes only. NEVER name a real person, NEVER describe a real person's likeness, no text, no letters,
  no logos. Do not mention composition, we add that.
- category: exactly one of BOLLYWOOD, HOLLYWOOD, SOUTH, OTT, MUSIC, EVENT, SPORTS, TV.
Return ONLY a JSON object with exactly these keys:
category, status, template, theme, kicker, title, stat_value, stat_label, ribbon_text, headline, slides,
instagram_caption, facebook_caption, image_prompt, source_outlet"""


class GeminiError(RuntimeError):
    pass


class Gemini:
    def __init__(self, settings, usage) -> None:
        self.s = settings
        self.usage = usage
        self._model: str | None = None
        self._names: list[str] = []

    # ---- model
    def model(self) -> str:
        if self._model:
            return self._model
        r = http.request("GET", f"{BASE}/models", params={"pageSize": 200},
                         headers={"x-goog-api-key": self.s.gemini_api_key}, timeout=30)
        if r.status_code >= 400:
            raise GeminiError(f"could not list Gemini models (HTTP {r.status_code}); check GEMINI_API_KEY")
        names = [m["name"].removeprefix("models/") for m in r.json().get("models", [])
                 if "generateContent" in m.get("supportedGenerationMethods", [])]
        self._names = names
        want = self.s.gemini_model.removeprefix("models/")
        if want:
            if want not in names:
                raise GeminiError(f"GEMINI_MODEL '{want}' not found. Available flash models: "
                                  + ", ".join(n for n in names if "flash" in n)[:500])
            self._model = want
        else:
            self._model = pick_model(names)
            log.info("GEMINI_MODEL not set, using %s", self._model)
        good, _, day = self.usage.store.cfg("gemini_good_model").partition("@")
        if good and day == f"{now_ist():%Y-%m-%d}" and good != self._model and good in names:  # the main one was busy last time
            log.info("starting with %s (worked last time)", good)
            self._model = good
        return self._model

    # ---- raw call
    def _generate(self, prompt: str, system: str = SYSTEM, temperature: float = 0.8) -> str:
        self.usage.check("gemini")
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": temperature},
        }
        tried: list[str] = []
        while True:
            model = self.model()
            tried.append(model)
            try:
                r = http.request("POST", f"{BASE}/models/{model}:generateContent", json=body,
                                 headers={"x-goog-api-key": self.s.gemini_api_key}, timeout=60, retries=1, backoff=3)
                busy = f"HTTP {r.status_code}" if r.status_code in (500, 502, 503, 504) else ""
            except requests.RequestException as e:  # too slow / connection dropped: Google is struggling
                r, busy = None, type(e).__name__
            self.usage.add("gemini")
            if not busy:
                break
            # Google's busy ("high demand") or too slow: try another free Flash model before giving up
            nxt = next((m for m in backup_models(self._names, model) if m not in tried), None)
            if not nxt or len(tried) >= 3 or self.usage.left("gemini") < 5:
                raise GeminiError(f"Gemini is overloaded right now ({busy}, tried {', '.join(tried)}). "
                                  "Try /run again in a few minutes.")
            log.warning("Gemini %s busy (%s), switching to %s", model, busy, nxt)
            self._model = nxt
        if model != tried[0] or len(tried) > 1:  # main one was busy: start with this one for the rest of today
            self.usage.store.set_cfg("gemini_good_model", f"{model}@{now_ist():%Y-%m-%d}")
        if r.status_code == 429:
            raise GeminiError("Gemini free quota hit (429). Will retry next run.")
        if r.status_code >= 400:
            raise GeminiError(f"Gemini HTTP {r.status_code}: {r.text[:200]}")
        data = r.json()
        try:
            return data["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError) as e:
            raise GeminiError(f"empty Gemini response ({data.get('promptFeedback', '')})") from e

    # ---- drafting
    def draft(self, story: dict, extra: str = "", keep: dict | None = None) -> Draft:
        """Draft a post for a story. keep={'template':..,'theme':..} pins those choices."""
        src_text = f"{story.get('title', '')}\n{story.get('summary', '')}"
        prompt = (f"STORY\nTitle: {story.get('title')}\nSummary: {story.get('summary', '')}\n"
                  f"Outlets reporting: {story.get('outlets') or story.get('source')}\nLink: {story.get('url')}\n"
                  f"Status (decided by us, do not change to confirmed): {story.get('status', 'rumour')}\n"
                  f"Category hint: {story.get('category', '')}\n")
        if keep:
            prompt += "".join(f"Use {k}: {v}\n" for k, v in keep.items() if v)
        if extra:
            prompt += extra + "\n"
        errors = ""
        last: Exception | None = None
        for attempt in range(3):
            text = self._generate(prompt + (f"\nYour previous answer was rejected: {errors}\nFix it." if errors else ""))
            try:
                d = Draft.model_validate(_loads(text))
                d = self._enforce(d, story, src_text, keep, final=attempt == 2)
                return d
            except (ValidationError, ValueError) as e:
                last = e
                errors = _short_errors(e)
                log.info("draft attempt %d rejected: %s", attempt + 1, errors)
        raise GeminiError(f"Gemini gave invalid drafts 3 times: {errors}") from last

    def _enforce(self, d: Draft, story: dict, src_text: str, keep: dict | None, final: bool) -> Draft:
        if story.get("status") == "rumour" and d.status != "rumour":
            raise ValueError("status must be 'rumour' for this story, with 'reportedly' in the captions")
        if keep:
            for k, v in keep.items():
                if v and getattr(d, k, v) != v:
                    d = d.model_copy(update={k: v})
        if d.template == "boxoffice" and not safety.stat_supported(d.stat_value or "", src_text):
            if not final:
                raise ValueError("stat_value numbers are not in the source text; use only reported figures "
                                 "or switch template to announcement")
            d = d.model_copy(update={"template": "announcement", "stat_value": None, "stat_label": None})
        problems = safety.prompt_name_problems(d.image_prompt, src_text)
        if problems:
            if not final:
                raise ValueError("image_prompt must not name or depict real people: " + "; ".join(problems))
            d = d.model_copy(update={"image_prompt": fallback_prompt(d.template, d.theme)})
        return d

    def new_image_prompt(self, story: dict, template: str, theme: str) -> str:
        sys = "You write prompts for an AI illustration model. Return JSON {\"image_prompt\": \"...\"}."
        src = f"{story.get('title', '')}\n{story.get('summary', '')}"
        ask = (f"Story: {story.get('title')}\nTemplate: {template}, theme: {theme}.\nWrite ONE all-lowercase, "
               "detailed cinematic illustrated scene for the background that matches the mood. Generic stylised "
               "figures or silhouettes only, never a real person's name or likeness, no text or logos. Pick a "
               "different setting or angle from the obvious one.")
        for _ in range(2):
            try:
                p = _loads(self._generate(ask, sys, temperature=1.0)).get("image_prompt", "")
            except ValueError:
                continue
            if len(p) > 40 and not safety.prompt_name_problems(p, src):
                return p
        return fallback_prompt(template, theme)

    def group(self, stories: list[dict]) -> list[list[str]]:
        """Ask Gemini which stories are the same news event (one call for up to 40 titles)."""
        if len(stories) < 2:
            return []
        lines = "\n".join(f"{s['id']}: {s['title']}" for s in stories[:40])
        sys = ("Group news headlines that describe the SAME event. Return JSON {\"groups\": [[id, id], ...]} "
               "with only groups of 2 or more. Different films or people are different events.")
        try:
            data = _loads(self._generate(lines, sys, temperature=0.1))
        except (ValueError, GeminiError) as e:
            log.info("grouping skipped: %s", e)
            return []
        return [[str(i) for i in g] for g in data.get("groups", []) if isinstance(g, list) and len(g) > 1]


def pick_model(names: list[str]) -> str:
    """Choose a stable Flash model when GEMINI_MODEL isn't set."""
    if "gemini-flash-latest" in names:
        return "gemini-flash-latest"
    bad = ("pro", "image", "tts", "live", "audio", "embedding", "exp", "preview", "thinking", "native")
    flash = [n for n in names if "flash" in n and not any(b in n for b in bad)]
    if not flash:
        flash = [n for n in names if "flash" in n]
    if not flash:
        raise GeminiError("no Gemini Flash model available to this key")

    def ver(n: str) -> tuple:
        nums = re.findall(r"\d+(?:\.\d+)?", n)
        return (float(nums[0]) if nums else 0.0, "lite" not in n)

    return sorted(flash, key=ver, reverse=True)[0]


def backup_models(names: list[str], current: str) -> list[str]:
    """Other free Flash models to try when the current one is overloaded, best first."""
    bad = ("pro", "image", "tts", "live", "audio", "embedding", "exp", "preview", "thinking", "native")
    out = [n for n in ("gemini-flash-latest", "gemini-flash-lite-latest") if n in names]
    rest = [n for n in names if "flash" in n and not any(b in n for b in bad) and n not in out]
    rest.sort(key=lambda n: (float((re.findall(r"\d+(?:\.\d+)?", n) or ["0"])[0]), "lite" not in n), reverse=True)
    return [n for n in out + rest if n != current]


FALLBACKS = {
    "boxoffice": "a classical dancer in a flowing costume on a grand theatre stage, heavy velvet drapes, brass "
                 "diyas and dhol drums glowing at the stage edge, golden spotlight, floating dust and bokeh",
    "announcement": "a dramatic film set at night, a lone silhouetted figure under a single spotlight, film "
                    "reels and a vintage cinema camera, haze, warm rim light and bokeh",
    "headline": "a glamorous city skyline at dusk seen from a rooftop, camera flashes and paparazzi silhouettes "
                "in soft focus, warm and moody cinematic light, bokeh",
    "event": "a red carpet leading to a grand awards hall, rows of spotlights, golden confetti in the air, "
             "elegant silhouettes in gowns and tuxedos, shimmering bokeh",
}
THEME_MOOD = {
    "maroon_gold": "rich maroon and gold palette", "teal_navy": "deep teal and midnight blue palette",
    "neon": "neon purple and hot pink palette", "festive": "festive orange, marigold and gold palette",
}


def fallback_prompt(template: str, theme: str) -> str:
    return f"{FALLBACKS.get(template, FALLBACKS['headline'])}, {THEME_MOOD.get(theme, '')}, movie-poster illustration"


def _loads(text: str) -> dict:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise ValueError(f"not valid JSON: {e.msg}") from e
    if isinstance(data, list) and data and isinstance(data[0], dict):
        data = data[0]
    if not isinstance(data, dict):
        raise ValueError("JSON must be an object")
    return data


def _short_errors(e: Exception) -> str:
    if isinstance(e, ValidationError):
        return "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors()[:8])
    return str(e)[:400]
