"""Rules a written analysis must pass before anyone sees it.

These catch the mistakes that can be found mechanically: numbers that are not in the
facts, changed percentages, promises about results, players or news entities that are
not there, and talk of things no source records. They cannot prove that every sentence
is true: a wrong claim made only in words can get through.
"""

from __future__ import annotations

import re
import unicodedata

from pydantic import BaseModel

MAX_TEXT = 1500
MAX_ITEMS = 8

_NUMBER = re.compile(r"(?<![A-Za-z0-9.])\d+(?:\.\d+)?(?![A-Za-z0-9])")
_PERCENT = re.compile(r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*(?:%|per ?cent\b|percent\b)", re.I)
_PROMISE = re.compile(
    r"guarantee|can(?:not|'t|’t) lose|bound to (?:win|lose)|(?:certain|sure) (?:to (?:win|lose)|win|victory|thing|bet)|"
    r"\bwill (?:\w+ly )?(?:win|lose|beat|triumph|prevail)\b|\bwinning is certain|confidence (?:score|level|rating)|"
    r"\bsurefire\b|\bno[- ]brainer\b|\bplace a bet\b|\bbet on\b",
    re.I,
)
# topics that no source records; naming one is only allowed to say it is unknown, or when news raises it
_TOPICS = {
    "injuries_and_availability": r"injur\w*|suspend\w*|suspension|ruled out|fitness|doubtful",
    "weather": r"weather|rain\w*|humid\w*|\bdew\b|forecast",
    "pitch_conditions": r"\bpitch\b|turning track",
    "market_data": r"\bodds\b|bookmaker\w*|betting market",
}
_UNKNOWN = re.compile(r"\b(?:no|not|none|nothing|neither|nor|cannot|unknown|unclear|without|unavailable|missing|lack\w*)\b|n['’]t\b", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
# an analysis has no reason to hold a link, an address or markup; injected news might try to add one
_LINK_OR_MARKUP = re.compile(
    r"(?i:https?:|javascript:|data:|\bwww\.)|[\w.+-]+@[\w-]+\.\w+|\]\s*\(|</?[A-Za-z][^>]*>|"
    r"\b[A-Za-z0-9-]{2,}\.(?:com|net|org|info|biz|xyz|online|site|app|bet|ru|cn|io|example)\b"
)


def _strings(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def _too_long(value) -> bool:
    if isinstance(value, str):
        return len(value) > MAX_TEXT
    if isinstance(value, dict):
        return any(map(_too_long, value.values()))
    if isinstance(value, list):
        return len(value) > MAX_ITEMS * 2 or any(map(_too_long, value))
    return False


def _matches(written: str, known: list[float]) -> bool:
    """Equal, or a fair rounding of a known number."""
    places = len(written.split(".")[1]) if "." in written else 0
    slack = 0.5 * 10**-places + 1e-9
    return any(abs(float(written) - k) <= slack for k in known)


def _plain(text: str) -> str:
    kept = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    return " ".join(re.split(r"[^a-z0-9]+", kept.lower())).strip()


def named_in(name: str, text: str) -> bool:
    return bool(_plain(name)) and f" {_plain(name)} " in f" {_plain(text)} "


def check_text(
    written: BaseModel, sources: str, unavailable: dict[str, str], news: str = "", *, percent_sources: str | None = None,
) -> list[str]:
    """`sources` is everything the model was shown. Returns what is wrong, empty if nothing.

    `percent_sources` narrows where a percentage may come from: outside text must not be
    able to put one into a match analysis.
    """
    data = written.model_dump()
    texts = _strings(data)
    everything = " \n".join(texts)
    problems: list[str] = []
    if any(c != "\n" and unicodedata.category(c).startswith("C") for t in texts for c in t):
        problems.append("The text holds hidden or control characters.")
    if found_link := _LINK_OR_MARKUP.search(everything):
        problems.append(f"'{found_link.group(0)[:40]}' looks like a link, address or markup. Write plain text only.")
    if _too_long(data):
        problems.append("Some text or lists are far too long; be brief.")

    known = [float(n) for n in _NUMBER.findall(sources)]
    percents = [float(n) for n in _PERCENT.findall(sources if percent_sources is None else percent_sources)]
    wrong_percents = sorted({p for p in _PERCENT.findall(everything) if not _matches(p, percents)})
    if wrong_percents:
        problems.append(f"These percentages are not allowed: {', '.join(wrong_percents)}. Quote only other facts' percentages, never the model's probabilities.")
    wrong = sorted({n for n in _NUMBER.findall(_PERCENT.sub(" ", everything)) if not _matches(n, known)})
    if wrong:
        problems.append(f"These numbers are not in the facts: {', '.join(wrong)}. Do not calculate or add numbers.")

    if found := _PROMISE.search(everything):
        problems.append(f"'{found.group(0)}' promises or rates an outcome. Describe likelihood only as the model gives it.")

    for gap, pattern in _TOPICS.items():
        if gap not in unavailable or re.search(pattern, news, re.I):
            continue
        for text in texts:
            if any(re.search(pattern, s, re.I) and not _UNKNOWN.search(s) for s in _SENTENCE.split(text)):
                problems.append(f"Nothing is known about {gap.replace('_', ' ')}; do not make claims about it.")
                break
    return problems


_FAVOUR = re.compile(r"favou?rite|favou?red|more likely|most likely|rated highest|has the edge|have the edge", re.I)


def check_favourite(written: BaseModel, favourite: str, others: list[str]) -> list[str]:
    """No sentence may call a side the favourite when the model rates another higher."""
    for text in _strings(written.model_dump()):
        for sentence in _SENTENCE.split(text):
            if not _FAVOUR.search(sentence) or _UNKNOWN.search(sentence) or named_in(favourite, sentence):
                continue
            if any(named_in(side, sentence) for side in others):
                return [f"The model rates {favourite} highest; do not call another side the favourite."]
    return []


def check_players(names: list[str], allowed: list[str]) -> list[str]:
    known = {_plain(a) for a in allowed}
    unknown = [n for n in names if _plain(n) not in known]
    return [f"These key players are not in the facts: {', '.join(unknown)}. Use listed names only, or none."] if unknown else []
