"""In-memory policy index with accent-insensitive keyword search (not semantic search)."""

import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Self

STOPWORDS = frozenset(
    {
        "a",
        "al",
        "con",
        "de",
        "del",
        "el",
        "en",
        "es",
        "la",
        "las",
        "lo",
        "los",
        "o",
        "para",
        "por",
        "que",
        "se",
        "su",
        "un",
        "una",
        "y",
    }
)
MIN_LIMIT = 1
MAX_LIMIT = 10

_TITLE_RE = re.compile(r"^# (POL-\d{3}) — (.+)$")
_SECTION_RE = re.compile(r"^## (\d+)\. (.+)$")
_TOKEN_RE = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True, slots=True)
class PolicyFragment:
    ref: str
    policy_id: str
    policy_title: str
    section_title: str
    text: str


@dataclass(frozen=True, slots=True)
class PolicyMatch:
    fragment: PolicyFragment
    score: int


def _tokens(text: str) -> list[str]:
    """Lowercase, strip accents, split on non-alphanumerics and drop stopwords."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return [token for token in _TOKEN_RE.findall(plain) if token not in STOPWORDS]


def _parse_policy(path: Path) -> list[PolicyFragment]:
    lines = path.read_text(encoding="utf-8").splitlines()
    header = _TITLE_RE.match(lines[0]) if lines else None
    if header is None:
        raise ValueError(f"{path.name}: la primera línea debe ser '# POL-NNN — Título'.")
    policy_id, policy_title = header.groups()
    if path.stem != policy_id:
        raise ValueError(f"{path.name}: el nombre del archivo no coincide con {policy_id}.")

    fragments: list[PolicyFragment] = []
    current: tuple[str, str] | None = None
    body: list[str] = []

    def flush() -> None:
        if current is not None:
            number, title = current
            fragments.append(
                PolicyFragment(
                    ref=f"{policy_id}#{number}",
                    policy_id=policy_id,
                    policy_title=policy_title,
                    section_title=title,
                    text="\n".join(body).strip(),
                )
            )

    for line in lines[1:]:
        section = _SECTION_RE.match(line)
        if section:
            flush()
            current, body = (section.group(1), section.group(2)), []
        else:
            body.append(line)
    flush()
    return fragments


class PolicyStore:
    def __init__(self, fragments: Sequence[PolicyFragment]) -> None:
        self.fragments: tuple[PolicyFragment, ...] = tuple(fragments)
        self._by_ref = {fragment.ref: fragment for fragment in self.fragments}
        self._title_tokens = {f.ref: Counter(_tokens(f.section_title)) for f in self.fragments}
        self._text_tokens = {f.ref: Counter(_tokens(f.text)) for f in self.fragments}

    @classmethod
    def from_directory(cls, directory: Path) -> Self:
        fragments: list[PolicyFragment] = []
        for path in sorted(directory.glob("POL-*.md")):
            fragments.extend(_parse_policy(path))
        return cls(fragments)

    def search(self, query: str, limit: int = 3) -> list[PolicyMatch]:
        """Score = sum over unique query tokens of 2 x title hits + 1 x text hits."""
        if not MIN_LIMIT <= limit <= MAX_LIMIT:
            raise ValueError(f"limit debe estar entre {MIN_LIMIT} y {MAX_LIMIT}.")
        query_tokens = set(_tokens(query))
        matches = []
        for fragment in self.fragments:
            title, text = self._title_tokens[fragment.ref], self._text_tokens[fragment.ref]
            score = sum(2 * title[token] + text[token] for token in query_tokens)
            if score > 0:
                matches.append(PolicyMatch(fragment, score))
        matches.sort(key=lambda match: (-match.score, match.fragment.ref))
        return matches[:limit]

    def get(self, ref: str) -> PolicyFragment | None:
        return self._by_ref.get(ref)
