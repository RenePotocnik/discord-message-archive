"""Full-text search over the archived messages (V6).

Queries run against the ``archived_messages_fts`` FTS5 index and are joined
back to ``archived_messages`` so the caller receives complete
:class:`~aggregator.models.ArchivedMessage` rows (content, author, jump link,
metadata). Results are scoped to a single guild and ordered by BM25 relevance
(``ORDER BY rank`` — lower is better).

The ``MATCH`` expression is always supplied by :mod:`aggregator.services.search`
as a list of quoted terms joined with ``AND``; user input never reaches SQLite
as raw FTS5 syntax, so there is no injection surface.
"""

from __future__ import annotations

from ..db.connection import Database
from ..models import ArchivedMessage

_SELECT_SQL = """
SELECT
    a.message_id, a.guild_id, a.channel_id, a.thread_id,
    a.author_id, a.author_username, a.author_display_name,
    a.content, a.created_at, a.edited_at, a.jump_url,
    a.attachments_json, a.embeds_json, a.stickers_json,
    a.message_type, a.archived_at, a.is_deleted, a.deleted_at
FROM archived_messages_fts f
JOIN archived_messages a ON a.message_id = f.rowid
WHERE f.guild_id = ? AND archived_messages_fts MATCH ?
ORDER BY rank
LIMIT ?
"""


def _row_to_message(row) -> ArchivedMessage:
    return ArchivedMessage(
        message_id=int(row[0]),
        guild_id=int(row[1]),
        channel_id=int(row[2]),
        thread_id=int(row[3]) if row[3] is not None else None,
        author_id=int(row[4]),
        author_username=str(row[5]),
        author_display_name=str(row[6]),
        content=str(row[7]),
        created_at=str(row[8]),
        edited_at=str(row[9]) if row[9] is not None else None,
        jump_url=str(row[10]),
        attachments_json=str(row[11]) if row[11] is not None else None,
        embeds_json=str(row[12]) if row[12] is not None else None,
        stickers_json=str(row[13]) if row[13] is not None else None,
        message_type=int(row[14]) if row[14] is not None else None,
        archived_at=str(row[15]),
        is_deleted=int(row[16]),
        deleted_at=str(row[17]) if row[17] is not None else None,
    )


class SearchRepository:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def search(
        self, guild_id: int, match_query: str, limit: int
    ) -> list[ArchivedMessage]:
        """Return up to ``limit`` archived messages matching ``match_query``.

        ``match_query`` must already be a valid FTS5 ``MATCH`` expression (see
        :func:`aggregator.services.search.build_match_query`).
        """

        if not match_query:
            return []
        rows = await self.db.fetchall(
            _SELECT_SQL, (guild_id, match_query, max(1, limit))
        )
        return [_row_to_message(row) for row in rows]