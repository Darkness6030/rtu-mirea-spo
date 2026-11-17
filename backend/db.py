import os
from collections.abc import AsyncIterator
from typing import Any

import psycopg
from psycopg.rows import dict_row

type Row = dict[str, Any]
type Connection = psycopg.AsyncConnection[Row]


async def db() -> AsyncIterator[Connection]:
    # The connection context commits on success and rolls back on any error.
    async with await psycopg.AsyncConnection.connect(
        os.environ["DATABASE_URL"], row_factory=dict_row
    ) as conn:
        yield conn


async def fetchone(conn: Connection, query, params=None) -> Row | None:
    async with conn.cursor() as cursor:
        await cursor.execute(query, params)
        return await cursor.fetchone()


async def fetchall(conn: Connection, query, params=None) -> list[Row]:
    async with conn.cursor() as cursor:
        await cursor.execute(query, params)
        return await cursor.fetchall()


async def rowcount(conn: Connection, query, params=None) -> int:
    async with conn.cursor() as cursor:
        await cursor.execute(query, params)
        return cursor.rowcount
