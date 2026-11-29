"""Loading, cleaning and splitting articles into LangChain documents."""

from __future__ import annotations

import html
import re
import unicodedata

from langchain_core.documents import Document
from pydantic import AwareDatetime, BaseModel, Field

CHUNK_CHARS = 600

_TAG = re.compile(r"<[^<>]*>")
_SCRIPT = re.compile(r"<(script|style)\b.*?</\1\s*>", re.I | re.S)
# GNews imports end their body with the publisher's name
_SOURCE_LINE = re.compile(r"^\s*Source:\s*[^\n]{0,120}\s*$", re.I | re.M)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


class Article(BaseModel):
    """One published article, as the website holds it."""

    id: int = Field(ge=1)
    title: str = Field(min_length=1, max_length=300)
    summary: str = Field("", max_length=2000)
    body: str = Field("", max_length=20_000)
    category: str = Field("", max_length=40)
    publisher: str | None = Field(None, max_length=120)
    url: str | None = Field(None, max_length=500, pattern=r"(?i)^https?://")
    published_at: AwareDatetime


def clean(text: str) -> str:
    """Plain text: no markup, control or invisible characters; paragraphs are kept."""
    text = html.unescape(text or "")
    text = _TAG.sub(" ", _SCRIPT.sub(" ", text))
    text = "".join(c for c in text if c == "\n" or not unicodedata.category(c).startswith("C"))
    lines = (" ".join(line.split()) for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def split(text: str, size: int = CHUNK_CHARS) -> list[str]:
    """Passages of at most `size` characters, broken between sentences where possible."""
    passages: list[str] = []
    current = ""
    for paragraph in text.split("\n"):
        for sentence in _SENTENCE_END.split(paragraph.strip()):
            while len(sentence) > size:  # a single very long sentence: cut at a space
                cut = sentence.rfind(" ", 0, size + 1)
                cut = cut if cut > 0 else size
                if current:
                    passages.append(current)
                    current = ""
                passages.append(sentence[:cut].strip())
                sentence = sentence[cut:].strip()
            if not sentence:
                continue
            if current and len(current) + 1 + len(sentence) > size:
                passages.append(current)
                current = ""
            current = f"{current} {sentence}".strip()
    if current:
        passages.append(current)
    return passages


def to_documents(article: Article) -> list[Document]:
    """An article as passages, each carrying where and when it was published."""
    title = " ".join(clean(article.title).split())
    summary = clean(article.summary)
    body = clean(_SOURCE_LINE.sub("", article.body or ""))
    # imported headlines repeat the summary as the body: say it once
    parts = [summary] if body in summary else [body] if summary in body else [summary, body]
    metadata = {
        "article_id": article.id,
        "title": title,
        "category": article.category,
        "publisher": article.publisher,
        "url": article.url,
        "published_at": article.published_at,
    }
    passages = split("\n".join(p for p in parts if p)) or [title]
    return [Document(page_content=p, metadata={**metadata, "passage": i}) for i, p in enumerate(passages)]
