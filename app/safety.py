"""Accuracy and legal guardrails: confirmed vs rumour, sensitive topics, real names in prompts."""
from __future__ import annotations

import re
from urllib.parse import urlparse

# Established outlets: one of these reporting a story makes it "confirmed".
MAJOR_OUTLETS = {
    # India
    "times of india": "timesofindia.indiatimes.com", "hindustan times": "hindustantimes.com",
    "the indian express": "indianexpress.com", "indian express": "indianexpress.com", "ndtv": "ndtv.com",
    "the hindu": "thehindu.com", "india today": "indiatoday.in", "news18": "news18.com",
    "mint": "livemint.com", "livemint": "livemint.com", "the economic times": "economictimes.indiatimes.com",
    "economic times": "economictimes.indiatimes.com", "deccan herald": "deccanherald.com",
    "firstpost": "firstpost.com", "moneycontrol": "moneycontrol.com", "pti": "ptinews.com", "ani": "aninews.in",
    "mid-day": "mid-day.com", "dna india": "dnaindia.com", "the quint": "thequint.com", "scroll.in": "scroll.in",
    "deccan chronicle": "deccanchronicle.com", "the new indian express": "newindianexpress.com",
    "manorama": "onmanorama.com", "the week": "theweek.in", "business standard": "business-standard.com",
    # International
    "reuters": "reuters.com", "associated press": "apnews.com", "ap news": "apnews.com", "bbc": "bbc.com",
    "cnn": "cnn.com", "the guardian": "theguardian.com", "the new york times": "nytimes.com",
    "los angeles times": "latimes.com", "variety": "variety.com", "deadline": "deadline.com",
    "the hollywood reporter": "hollywoodreporter.com", "people": "people.com", "billboard": "billboard.com",
    "rolling stone": "rollingstone.com", "entertainment weekly": "ew.com", "usa today": "usatoday.com",
}
# Entertainment trade / film sites: count as established for confirming film news, not for sensitive topics.
ENTERTAINMENT_OUTLETS = {
    "bollywood hungama": "bollywoodhungama.com", "filmfare": "filmfare.com", "pinkvilla": "pinkvilla.com",
    "koimoi": "koimoi.com", "sacnilk": "sacnilk.com", "box office india": "boxofficeindia.com",
    "123telugu": "123telugu.com", "cinema express": "cinemaexpress.com", "ottplay": "ottplay.com",
    "screen rant": "screenrant.com", "collider": "collider.com", "e! news": "eonline.com",
}


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").lower().strip())


def outlet_tier(name_or_url: str) -> str:
    """'major', 'entertainment' or '' for an outlet name or URL."""
    s = _norm(name_or_url)
    host = urlparse(s).netloc.removeprefix("www.") if "://" in s else ""
    for table, tier in ((MAJOR_OUTLETS, "major"), (ENTERTAINMENT_OUTLETS, "entertainment")):
        for name, domain in table.items():
            if host and (host == domain or host.endswith("." + domain)):
                return tier
            if not host and (s == name or s == domain or s.endswith("." + domain)):
                return tier
    return ""


def story_status(outlets: list[str]) -> str:
    """Confirmed only if at least one established news outlet reports it."""
    return "confirmed" if any(outlet_tier(o) for o in outlets) else "rumour"


SENSITIVE = {
    "death": r"\b(dies|died|death|dead|passes away|passed away|demise|funeral|last rites|killed|rip)\b",
    "health": r"\b(hospitali[sz]ed|icu|ventilator|cancer|surgery|illness|health scare|diagnosed|admitted to hospital|critical condition)\b",
    "arrest": r"\b(arrest(ed)?|detained|custody|fir|police case|charge ?sheet|jailed|jail|bail)\b",
    "crime": r"\b(murder|assault|rape|harass(ment|ed)?|fraud|scam|drug(s)? (case|bust)|molest(ation|ed)?|abuse)\b",
    "pregnancy": r"\b(pregnan(t|cy)|baby bump|expecting (a|their|her first) (baby|child)|maternity)\b",
}
MINORS = r"\b(minor|minors|underage|toddler|newborn|schoolgirl|schoolboy|child star|kids?|children|([1-9]|1[0-7])[- ]year[- ]old)\b"


def sensitive_topics(text: str) -> list[str]:
    low = (text or "").lower()
    return [k for k, rx in SENSITIVE.items() if re.search(rx, low)]


def check_story(text: str, outlets: list[str], status: str) -> tuple[bool, str]:
    """Is this story allowed at all? Returns (ok, reason)."""
    topics = sensitive_topics(text)
    if topics and not any(outlet_tier(o) == "major" for o in outlets):
        return False, f"sensitive ({', '.join(topics)}) without a major outlet"
    if re.search(MINORS, (text or "").lower()) and (status == "rumour" or topics):
        return False, "involves minors in a gossip/sensitive context"
    return True, ""


# ---------------------------------------------------------------- real names in image prompts
KNOWN_NAMES = """
shah rukh khan|srk|salman khan|aamir khan|akshay kumar|ajay devgn|hrithik roshan|ranbir kapoor|ranveer singh
|deepika padukone|alia bhatt|katrina kaif|priyanka chopra|kareena kapoor|anushka sharma|shraddha kapoor
|kriti sanon|janhvi kapoor|sara ali khan|ananya panday|vicky kaushal|kartik aaryan|varun dhawan|tiger shroff
|sidharth malhotra|kiara advani|ayushmann khurrana|rajkummar rao|shahid kapoor|taapsee pannu|vidya balan
|amitabh bachchan|abhishek bachchan|aishwarya rai|jaya bachchan|rekha|madhuri dixit|kajol|sunny deol
|bobby deol|dharmendra|anil kapoor|sanjay dutt|saif ali khan|kangana ranaut|sonam kapoor|tabu|rani mukerji
|triptii dimri|rashmika mandanna|samantha ruth prabhu|nayanthara|prabhas|allu arjun|ram charan|jr ntr
|mahesh babu|vijay deverakonda|rajinikanth|kamal haasan|thalapathy vijay|ajith kumar|suriya|dhanush
|yash|rishab shetty|mohanlal|mammootty|fahadh faasil|dulquer salmaan|keerthy suresh|pooja hegde
|sai pallavi|tamannaah|tamannaah bhatia|kiccha sudeep|vijay sethupathi|chiranjeevi|nani|ss rajamouli
|karan johar|sanjay leela bhansali|rohit shetty|atlee|lokesh kanagaraj|prashanth neel|sandeep reddy vanga
|ar rahman|arijit singh|shreya ghoshal|badshah|diljit dosanjh|honey singh|anirudh ravichander
|taylor swift|beyonce|rihanna|selena gomez|ariana grande|justin bieber|zendaya|tom holland|tom cruise
|leonardo dicaprio|brad pitt|angelina jolie|margot robbie|ryan gosling|timothee chalamet|dwayne johnson
|scarlett johansson|robert downey jr|chris hemsworth|chris evans|jennifer lopez|kim kardashian|kylie jenner
|kanye west|drake|the weeknd|dua lipa|billie eilish|harry styles|sabrina carpenter|blake lively|ryan reynolds
|sydney sweeney|pedro pascal|keanu reeves|will smith|jennifer aniston|christopher nolan|steven spielberg
|bts|blackpink|jungkook|lisa|jennie|rose|jisoo|v
""".replace("\n", "")
_KNOWN = [n.strip() for n in KNOWN_NAMES.split("|") if n.strip()]
AMBIGUOUS = {"v", "lisa", "rose", "yash", "nani", "drake", "tabu", "rekha", "jennie", "jisoo", "bts", "suriya"}
GENERIC_CAPS = {
    "bollywood", "hollywood", "tollywood", "kollywood", "south", "indian", "india", "mumbai", "hyderabad",
    "chennai", "los", "angeles", "box", "office", "day", "red", "carpet", "the", "a", "an", "new", "film",
    "trailer", "awards", "night", "diwali", "holi", "eid", "christmas", "monday", "tuesday", "wednesday",
    "thursday", "friday", "saturday", "sunday", "january", "february", "march", "april", "may", "june", "july",
    "august", "september", "october", "november", "december", "netflix", "prime", "video", "ott", "season",
    "episode", "first", "look", "teaser", "release", "date", "song", "music", "music video", "breaking",
    "exclusive", "official", "update", "news", "star", "stars", "fans", "cinema", "movie", "series",
}


def names_in_text(text: str) -> set[str]:
    """Likely person names in story text: runs of 2-3 Capitalised words not in the generic list."""
    out = set()
    for m in re.finditer(r"\b([A-Z][a-zA-Z'’.-]+(?:\s+[A-Z][a-zA-Z'’.-]+){1,2})\b", text or ""):
        words = [w.strip("'’.").lower().removesuffix("'s").removesuffix("’s") for w in m.group(1).split()]
        if not any(w in GENERIC_CAPS for w in words):
            out.add(" ".join(words))
    return out


def prompt_name_problems(prompt: str, story_text: str = "") -> list[str]:
    """Reasons this image prompt might target a real person. Empty list means OK."""
    low = " " + re.sub(r"[^a-z0-9 ]", " ", (prompt or "").lower()) + " "
    low = re.sub(r"\s+", " ", low)
    problems = []
    for n in _KNOWN:
        if n in AMBIGUOUS:  # ordinary words too ("a rose garden"): flag only when Capitalised
            if re.search(rf"\b{re.escape(n.capitalize())}\b", prompt or "") or (
                    n == "bts" and re.search(r"\bBTS\b", prompt or "")):
                problems.append(f"names '{n}'")
            continue
        if f" {n} " in low:
            problems.append(f"names '{n}'")
    for n in names_in_text(story_text):
        parts = [p for p in n.split() if len(p) >= 4]
        if f" {n} " in low or any(f" {p} " in low for p in parts):
            problems.append(f"uses story name '{n}'")
    # we ask Gemini for an all-lowercase prompt, so Capitalised word pairs are suspicious
    for m in re.finditer(r"\b([A-Z][a-z]+)\s+([A-Z][a-z]+)\b", prompt or ""):
        if m.group(1).lower() not in GENERIC_CAPS and m.group(2).lower() not in GENERIC_CAPS:
            problems.append(f"looks like a name '{m.group(0)}'")
    for w in ("lookalike", "look-alike", "likeness", "portrait of", "resembling", "photo of"):
        if w in low:
            problems.append(f"asks for '{w}'")
    return sorted(set(problems))


def stat_supported(stat_value: str, source_text: str) -> bool:
    """Box office numbers must come from the source: every number in the stat must appear there."""
    nums = re.findall(r"\d+(?:\.\d+)?", (stat_value or "").replace(",", ""))
    if not nums:
        return False
    src = (source_text or "").replace(",", "")
    return all(re.search(rf"(?<![\d.]){re.escape(n)}(?![\d])", src) for n in nums)
