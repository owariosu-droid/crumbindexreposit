from safeguards import blocked, secret
import os
from datetime import datetime
from typing import Optional

import aiosqlite
import discord
from dotenv import load_dotenv


load_dotenv()
DATABASE_PATH = os.getenv("DATABASE_PATH", "assistant_index.db")


CREATE_MESSAGES_TABLE = """
CREATE TABLE IF NOT EXISTS messages (
    message_id INTEGER PRIMARY KEY,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    channel_name TEXT NOT NULL,
    author_id INTEGER NOT NULL,
    author_name TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    jump_url TEXT NOT NULL
);
"""

CREATE_ATTACHMENTS_TABLE = """
CREATE TABLE IF NOT EXISTS attachments (
    attachment_id INTEGER PRIMARY KEY,
    message_id INTEGER NOT NULL,
    guild_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL,
    channel_name TEXT NOT NULL,
    author_id INTEGER NOT NULL,
    author_name TEXT NOT NULL,
    filename TEXT NOT NULL,
    content_type TEXT,
    size INTEGER NOT NULL DEFAULT 0,
    url TEXT NOT NULL,
    created_at TEXT NOT NULL,
    jump_url TEXT NOT NULL
);
"""

INDEXES = [
    "CREATE INDEX IF NOT EXISTS crumb_recent ON messages(guild_id,created_at DESC)",
    "CREATE INDEX IF NOT EXISTS crumb_near ON messages(guild_id,channel_id,created_at)",
    "CREATE INDEX IF NOT EXISTS crumb_files ON attachments(guild_id,created_at DESC)",
    "CREATE INDEX IF NOT EXISTS crumb_parent ON attachments(message_id)",
    "CREATE INDEX IF NOT EXISTS crumb_author ON messages(guild_id,author_id,created_at,message_id)",
    """
    CREATE INDEX IF NOT EXISTS idx_messages_guild
    ON messages(guild_id);
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_messages_channel
    ON messages(channel_id);
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_messages_author
    ON messages(author_id);
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_attachments_guild
    ON attachments(guild_id);
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_attachments_channel
    ON attachments(channel_id);
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_attachments_filename
    ON attachments(filename);
    """,
]


async def init_database():
    async with aiosqlite.connect(DATABASE_PATH) as db:
        await db.execute(CREATE_MESSAGES_TABLE)
        await db.execute(CREATE_ATTACHMENTS_TABLE)

        for statement in INDEXES:
            await db.execute(statement)

        await db.commit()


def omit(message):
    return (message.author.bot or blocked(message.channel.id,message.channel.name)
            or secret(message.content) or secret(message.author.display_name)
            or any(secret(a.filename) for a in message.attachments))

def message_row(message: discord.Message):
    if omit(message):
        return None

    content = message.content.strip()

    # Textless messages are still useful if they have attachments,
    # but only attachments need to be stored in that case.
    if not content:
        return None

    return (
        message.id,
        message.guild.id,
        message.channel.id,
        getattr(message.channel, "name", str(message.channel)),
        message.author.id,
        message.author.display_name,
        content,
        message.created_at.isoformat(),
        message.jump_url,
    )


def attachment_rows(message: discord.Message):
    if omit(message):
        return []

    rows = []

    for attachment in message.attachments:
        rows.append(
            (
                attachment.id,
                message.id,
                message.guild.id,
                message.channel.id,
                getattr(message.channel, "name", str(message.channel)),
                message.author.id,
                message.author.display_name,
                attachment.filename,
                attachment.content_type,
                attachment.size,
                "",  # Discord CDN URLs can contain signed access parameters.
                message.created_at.isoformat(),
                message.jump_url,
            )
        )

    return rows


async def upsert_message(
    message: discord.Message,
    guild_id: int,
):
    if message.guild is None or message.guild.id != guild_id:
        return

    row = message_row(message)

    async with aiosqlite.connect(DATABASE_PATH) as db:
        if row is not None:
            await db.execute(
                """
                INSERT INTO messages (
                    message_id,
                    guild_id,
                    channel_id,
                    channel_name,
                    author_id,
                    author_name,
                    content,
                    created_at,
                    jump_url
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(message_id) DO UPDATE SET
                    guild_id = excluded.guild_id,
                    channel_id = excluded.channel_id,
                    channel_name = excluded.channel_name,
                    author_id = excluded.author_id,
                    author_name = excluded.author_name,
                    content = excluded.content,
                    created_at = excluded.created_at,
                    jump_url = excluded.jump_url
                """,
                row,
            )
        else:
            # If an edit removed all text, remove the old text row.
            await db.execute(
                "DELETE FROM messages WHERE message_id = ?",
                (message.id,),
            )

        # Refresh attachment rows for this message so edits/removals stay correct.
        await db.execute(
            "DELETE FROM attachments WHERE message_id = ?",
            (message.id,),
        )

        rows = attachment_rows(message)
        if rows:
            await db.executemany(
                """
                INSERT INTO attachments (
                    attachment_id,
                    message_id,
                    guild_id,
                    channel_id,
                    channel_name,
                    author_id,
                    author_name,
                    filename,
                    content_type,
                    size,
                    url,
                    created_at,
                    jump_url
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(attachment_id) DO UPDATE SET
                    message_id = excluded.message_id,
                    guild_id = excluded.guild_id,
                    channel_id = excluded.channel_id,
                    channel_name = excluded.channel_name,
                    author_id = excluded.author_id,
                    author_name = excluded.author_name,
                    filename = excluded.filename,
                    content_type = excluded.content_type,
                    size = excluded.size,
                    url = excluded.url,
                    created_at = excluded.created_at,
                    jump_url = excluded.jump_url
                """,
                rows,
            )

        await db.commit()


async def upsert_batches(message_rows, attachment_rows_batch):
    if not message_rows and not attachment_rows_batch:
        return

    async with aiosqlite.connect(DATABASE_PATH) as db:
        if message_rows:
            await db.executemany(
                """
                INSERT INTO messages (
                    message_id,
                    guild_id,
                    channel_id,
                    channel_name,
                    author_id,
                    author_name,
                    content,
                    created_at,
                    jump_url
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(message_id) DO UPDATE SET
                    guild_id = excluded.guild_id,
                    channel_id = excluded.channel_id,
                    channel_name = excluded.channel_name,
                    author_id = excluded.author_id,
                    author_name = excluded.author_name,
                    content = excluded.content,
                    created_at = excluded.created_at,
                    jump_url = excluded.jump_url
                """,
                message_rows,
            )

        if attachment_rows_batch:
            await db.executemany(
                """
                INSERT INTO attachments (
                    attachment_id,
                    message_id,
                    guild_id,
                    channel_id,
                    channel_name,
                    author_id,
                    author_name,
                    filename,
                    content_type,
                    size,
                    url,
                    created_at,
                    jump_url
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(attachment_id) DO UPDATE SET
                    message_id = excluded.message_id,
                    guild_id = excluded.guild_id,
                    channel_id = excluded.channel_id,
                    channel_name = excluded.channel_name,
                    author_id = excluded.author_id,
                    author_name = excluded.author_name,
                    filename = excluded.filename,
                    content_type = excluded.content_type,
                    size = excluded.size,
                    url = excluded.url,
                    created_at = excluded.created_at,
                    jump_url = excluded.jump_url
                """,
                attachment_rows_batch,
            )

        await db.commit()


async def delete_indexed_message(*message_ids):
    if not message_ids:return
    values=[(mid,) for mid in message_ids]
    async with aiosqlite.connect(DATABASE_PATH,timeout=10) as db:
        for table in ("messages","attachments"):
            await db.executemany(f"DELETE FROM {table} WHERE message_id=?",values)
        if await db.execute_fetchall("SELECT 1 FROM sqlite_master WHERE type='table' AND name='crumb_vectors'"):
            await db.executemany("DELETE FROM crumb_vectors WHERE mid=?",values)
        await db.commit()


async def counts(guild_id, channel_ids):
    ids = list(channel_ids)
    if not ids:
        return 0, 0
    totals = [0,0]
    async with aiosqlite.connect(DATABASE_PATH) as db:
        for start in range(0,len(ids),500):
            batch=ids[start:start+500]
            marks=','.join('?' for _ in batch)
            for n,table in enumerate(("messages","attachments")):
                result=await db.execute_fetchall(f"SELECT COUNT(*) FROM {table} WHERE guild_id=? AND channel_id IN ({marks})",(guild_id,*batch))
                totals[n]+=result[0][0]
    return tuple(totals)


async def latest_indexed_time(
    channel_id: int,
) -> Optional[datetime]:
    async with aiosqlite.connect(DATABASE_PATH) as db:
        cursor = await db.execute(
            """
            SELECT MAX(created_at)
            FROM (
                SELECT created_at FROM messages WHERE channel_id = ?
                UNION ALL
                SELECT created_at FROM attachments WHERE channel_id = ?
            )
            """,
            (channel_id, channel_id),
        )
        row = await cursor.fetchone()

    if not row or not row[0]:
        return None

    return datetime.fromisoformat(row[0])


async def fetch_message_candidates(
    guild_id: int,
    search_terms=None,
    channel_id=None,
    author_id=None,
    limit=2000,
):
    conditions = ["guild_id = ?"]
    params = [guild_id]

    if channel_id is not None:
        conditions.append("channel_id = ?")
        params.append(channel_id)

    if author_id is not None:
        conditions.append("author_id = ?")
        params.append(author_id)

    if search_terms:
        term_conditions = []
        for term in search_terms:
            term_conditions.append("LOWER(content) LIKE ?")
            params.append(f"%{term.lower()}%")

        conditions.append("(" + " OR ".join(term_conditions) + ")")

    params.append(limit)

    sql = f"""
        SELECT
            message_id,
            channel_id,
            channel_name,
            author_id,
            author_name,
            content,
            created_at,
            jump_url
        FROM messages
        WHERE {" AND ".join(conditions)}
        ORDER BY created_at DESC
        LIMIT ?
    """

    async with aiosqlite.connect(DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(sql, params)
        return await cursor.fetchall()


async def fetch_attachment_candidates(
    guild_id: int,
    search_terms=None,
    channel_id=None,
    author_id=None,
    limit=2000,
):
    conditions = ["guild_id = ?"]
    params = [guild_id]

    if channel_id is not None:
        conditions.append("channel_id = ?")
        params.append(channel_id)

    if author_id is not None:
        conditions.append("author_id = ?")
        params.append(author_id)

    if search_terms:
        term_conditions = []

        for term in search_terms:
            term_conditions.append(
                "(LOWER(filename) LIKE ? OR LOWER(COALESCE(content_type, '')) LIKE ?)"
            )
            like = f"%{term.lower()}%"
            params.extend([like, like])

        conditions.append("(" + " OR ".join(term_conditions) + ")")

    params.append(limit)

    sql = f"""
        SELECT
            attachment_id,
            (SELECT m.content FROM messages m WHERE m.message_id=attachments.message_id AND m.guild_id=attachments.guild_id) AS parent_content,
            message_id,
            channel_id,
            channel_name,
            author_id,
            author_name,
            filename,
            content_type,
            size,
            url,
            created_at,
            jump_url
        FROM attachments
        WHERE {" AND ".join(conditions)}
        ORDER BY created_at DESC
        LIMIT ?
    """

    async with aiosqlite.connect(DATABASE_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(sql, params)
        return await cursor.fetchall()
