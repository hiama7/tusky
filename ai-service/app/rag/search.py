"""Word search (BM25) over news passages, with a time window and team names."""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from datetime import datetime, timedelta

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever

from .documents import Article, to_documents

K1, B = 1.5, 0.75

# the same words and aliases the website uses to compare club names
# (backend/PREDICTX/src/services/standingsService.js)
_NOISE = frozenset("fc cf afc sc sv ac as rc cd ud ssc us ss club de calcio estac".split())
_ALIASES = {"rennes": "stade rennais"}
_STOP = frozenset("a an and are as at be by for from has in is it of on or that the to was were will with vs".split())


def _words(text: str) -> list[str]:
    plain = "".join(c for c in unicodedata.normalize("NFD", text or "") if not unicodedata.combining(c))
    return [w for w in re.split(r"[^a-z0-9]+", plain.lower()) if w]


def terms(text: str) -> list[str]:
    return [w for w in _words(text) if w not in _STOP]


def team_key(name: str) -> str:
    key = " ".join(w for w in _words(name) if w not in _NOISE and not w.isdigit())
    return _ALIASES.get(key, key)


def mentioned(text: str, teams: list[str]) -> list[str]:
    """The teams named in the text, as whole words. Nicknames are not recognised."""
    haystack = f" {team_key(text)} "
    return [t for t in teams if team_key(t) and f" {team_key(t)} " in haystack]


def bm25(query: list[str], documents: list[list[str]]) -> list[float]:
    if not documents:
        return []
    average = sum(map(len, documents)) / len(documents) or 1
    containing = Counter(word for d in documents for word in set(d))
    scores = []
    for document in documents:
        counts = Counter(document)
        score = 0.0
        for word in set(query):
            if not counts[word]:
                continue
            rarity = math.log(1 + (len(documents) - containing[word] + 0.5) / (containing[word] + 0.5))
            score += rarity * counts[word] * (K1 + 1) / (counts[word] + K1 * (1 - B + B * len(document) / average))
        scores.append(score)
    return scores


class NewsRetriever(BaseRetriever):
    """The best passage of each matching article published in [as_of - days, as_of).

    With `teams`, an article must name one of them. With a query, passages must share a
    word with it and the closest come first; without one, those naming more of the teams
    come first, then the newest. Team names are shared between sports, so pass `category`.
    """

    articles: list[Article]
    as_of: datetime
    teams: list[str] = []
    category: str | None = None
    days: int = 14
    limit: int = 5

    def _get_relevant_documents(self, query: str, *, run_manager: CallbackManagerForRetrieverRun) -> list[Document]:
        wanted = terms(query)
        if not wanted and not self.teams:
            return []
        since = self.as_of - timedelta(days=self.days)
        passages: list[Document] = []
        for article in self.articles:
            # never anything published at or after the cut-off
            if not since <= article.published_at < self.as_of:
                continue
            if self.category and article.category.lower() != self.category.lower():
                continue
            named = mentioned(f"{article.title} . {article.summary} . {article.body}", self.teams)
            if self.teams and not named:
                continue
            for document in to_documents(article):
                document.metadata["teams"] = named
                passages.append(document)

        scores = bm25(wanted, [terms(f"{d.metadata['title']} {d.page_content}") for d in passages])
        ranked = sorted(
            zip(scores, passages),
            key=lambda pair: (pair[0] if wanted else len(pair[1].metadata["teams"]), pair[1].metadata["published_at"]),
            reverse=True,
        )
        found: list[Document] = []
        seen: set = set()
        for score, document in ranked:
            if wanted and score <= 0:
                continue
            keys = {document.metadata["article_id"], tuple(_words(document.metadata["title"]))}
            if keys & seen:  # one passage per article, and the same headline only once
                continue
            seen |= keys
            found.append(document)
            if len(found) == self.limit:
                break
        return found
