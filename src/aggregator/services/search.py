"""Archive search service (V6).

Turns a free-text query into an FTS5 ``MATCH`` expression and runs it through
the search repository.

Matching is *term based*, not whole-phrase: the query is split on whitespace and
each term is looked for somewhere in the message — in any order and any position
— in the message content or the author display name.

Semantics: a match covering **all** of the query terms is preferred and ranked
first, but partial matches are still returned, so a search never comes back empty
just because the user included words that do not co-occur.

User input is never interpolated into the ``MATCH`` expression as raw FTS5
syntax: each term is wrapped in double quotes (embedded quotes are doubled) and
the quoted terms are joined with ``OR``. This keeps the query safe from FTS5
operator injection and from syntax errors caused by punctuation.
"""

from __future__ import annotations

import re

from ..models import ArchivedMessage
from ..repository.search_repo import SearchRepository

# Number of results returned for a bot-tag search. Fine-grained, per-guild
# configuration of this limit (and other filters) arrives with the slash
# commands in a later milestone.
DEFAULT_SEARCH_LIMIT = 5
MIN_SEARCH_LIMIT = 1
MAX_SEARCH_LIMIT = 50

# Characters stripped from the start/end of a term. Internal characters are
# preserved (so "c++" or "node.js" survive), only surrounding punctuation is
# trimmed away.
_TERM_EDGE_CHARS = "\"'“”‘’`()[]{}<>.,;:!?…—–-_/\\|*"
_WHITESPACE = re.compile(r"\s+")


def clamp_search_limit(limit: int) -> int:
    """Clamp a result limit into the supported ``[1, 50]`` range."""

    try:
        value = int(limit)
    except (TypeError, ValueError):
        value = DEFAULT_SEARCH_LIMIT
    return max(MIN_SEARCH_LIMIT, min(MAX_SEARCH_LIMIT, value))


def extract_terms(query: str) -> list[str]:
    """Split ``query`` into search terms.

    Terms are whitespace separated; surrounding punctuation is trimmed and
    duplicates (case-insensitive) are dropped while preserving order.
    """

    terms: list[str] = []
    seen: set[str] = set()
    for raw in _WHITESPACE.split((query or "").strip()):
        term = raw.strip(_TERM_EDGE_CHARS)
        if not term:
            continue
        key = term.casefold()
        if key in seen:
            continue
        seen.add(key)
        terms.append(term)
    return terms


def build_match_query(terms: list[str]) -> str:
    """Build an FTS5 ``MATCH`` expression from ``terms``.

    Every term becomes a quoted phrase and the phrases are combined with
    ``OR``, so a message only needs to contain *some* of the terms to match.
    Messages containing *all* the terms are ranked above partial matches by
    :meth:`SearchService.search`. Returns an empty string when there are no
    terms.
    """

    if not terms:
        return ""
    quoted = ['"' + term.replace('"', '""') + '"' for term in terms]
    return " OR ".join(quoted)


def _normalize_token(value: str) -> str:
    """Reduce ``value`` to its lowercase alphanumeric core (for comparisons)."""

    return re.sub(r"[^a-z0-9]", "", value.casefold())


def _matched_term_count(
    content: str, author_display_name: str, terms: list[str]
) -> int:
    """Return how many of ``terms`` occur in the message text/author name.

    Used only to rank results: matches covering more of the query terms sort
    first. Comparison is token based (case- and punctuation-insensitive), which
    mirrors how FTS5 tokenizes the indexed columns.
    """

    wanted = {_normalize_token(term) for term in terms}
    wanted.discard("")
    tokens = set(
        re.findall(r"[a-z0-9]+", f"{content} {author_display_name}".casefold())
    )
    return len(wanted & tokens)


class SearchService:
    def __init__(self, repo: SearchRepository) -> None:
        self.repo = repo

    async def search(
        self,
        guild_id: int,
        query: str,
        limit: int = DEFAULT_SEARCH_LIMIT,
    ) -> list[ArchivedMessage]:
        """Return up to ``limit`` archived messages matching ``query``.

        Results are ordered so that messages containing the most query terms
        come first (all terms before partial matches); ties keep the FTS5/BM25
        relevance order.
        """

        terms = extract_terms(query)
        if not terms:
            return []
        limit = clamp_search_limit(limit)
        match_query = build_match_query(terms)
        # Fetch a bounded candidate pool (not just ``limit`` rows): the
        # repository orders by BM25, which can put a partial match above a
        # full match, so we need headroom before re-ranking by term coverage.
        pool = await self.repo.search(
            guild_id, match_query, max(limit, MAX_SEARCH_LIMIT)
        )
        # Stable sort: preserves the repository's BM25 order within a group.
        pool.sort(
            key=lambda row: -_matched_term_count(
                row.content, row.author_display_name, terms
            )
        )
        return pool[:limit]