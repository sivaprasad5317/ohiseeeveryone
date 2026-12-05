"""Background scenes from Cloudflare Workers AI (free plan). Background only: all text is added by Pillow."""
from __future__ import annotations

import base64
import io
import logging
import random

from PIL import Image

from . import config as C
from . import http, safety

log = logging.getLogger("imagegen")

COMPOSITION = {
    "right": ("composition: the main subject sits in the left third of the frame; the right half and the bottom "
              "quarter are calm, darker, uncluttered space (soft drapes, haze or bokeh only) left empty for text"),
    "bottom": ("composition: the main subject sits in the upper half of the frame; the lower 45 percent is calm, "
               "darker, uncluttered space (soft floor, haze or bokeh only) left empty for text"),
}
STYLE = ("cinematic movie-poster illustration, warm cinematic lighting, soft bokeh, gentle vignette, deep rich "
         "colours, highly detailed, painterly. absolutely no text, no letters, no words, no logos, no watermark, "
         "no signage, no real people")
LAYOUT = {"boxoffice": "right", "announcement": "right", "headline": "bottom", "event": "bottom"}


class ImageError(RuntimeError):
    pass


def full_prompt(scene: str, template: str) -> str:
    return f"{scene.strip().rstrip('.')}. {COMPOSITION[LAYOUT.get(template, 'right')]}. {STYLE}."


def generate(settings, usage, scene: str, template: str, seed: int | None = None, story_text: str = "") -> Image.Image:
    problems = safety.prompt_name_problems(scene, story_text)
    if problems:  # last line of defence; gemini.py already retries
        raise ImageError("image prompt rejected: " + "; ".join(problems))
    model = settings.cf_image_model
    cost = C.NEURONS_PER_IMAGE.get(model, 400)
    usage.check("cf", cost)
    seed = seed if seed is not None else random.randint(1, 2**31 - 1)
    prompt = full_prompt(scene, template)[:2000]
    url = f"https://api.cloudflare.com/client/v4/accounts/{settings.cf_account_id}/ai/run/{model}"
    headers = {"Authorization": f"Bearer {settings.cf_api_token}"}
    if "flux-2" in model:  # FLUX.2 models take multipart form data
        files = {"prompt": (None, prompt), "width": (None, "1024"), "height": (None, "1280"), "seed": (None, str(seed))}
        r = http.request("POST", url, headers=headers, files=files, timeout=120, retries=2)
    else:  # flux-1-schnell: JSON, square output only
        r = http.request("POST", url, headers=headers, json={"prompt": prompt, "steps": 8, "seed": seed},
                         timeout=120, retries=2)
    usage.add("cf", cost)
    if r.status_code >= 400:
        try:
            msg = "; ".join(e.get("message", "") for e in r.json().get("errors", []))
        except ValueError:
            msg = r.text[:200]
        raise ImageError(f"Cloudflare HTTP {r.status_code}: {msg}")
    data = r.json()
    b64 = (data.get("result") or {}).get("image") or data.get("image")
    if not b64:
        raise ImageError("Cloudflare returned no image")
    img = Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")
    log.info("image %sx%s from %s (seed %s)", img.width, img.height, model.split("/")[-1], seed)
    return img
