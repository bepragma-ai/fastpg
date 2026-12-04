import asyncio
from typing import Optional, Dict, List, Any, Callable
from databases.interfaces import Record
from databases.core import Transaction
from databases import Database

from .constants import ConnectionType

from .utils import async_sql_logger
from .print import print_red


class AsyncPostgresDBConnection:
    """Asynchronous PostgreSQL database wrapper.

    Parameters
    ----------
    conn_type: str
        Specifies ``READ``, ``WRITE``, or an independent ``EXTERNAL`` database.
    max_retries: int, optional
        Number of retry attempts before failing to connect.
    retry_delay: int, optional
        Delay in seconds between retries.
    """

    def __init__(self, conn_name: str, conn_type: ConnectionType, db_uri: str, max_retries: int = 3, retry_delay: int = 2) -> None:
        self.conn_name = conn_name
        self.conn_type = conn_type
        self.db_uri = db_uri
        self.max_retries = max_retries
        self.retry_delay = retry_delay
        self.database: Optional[Database] = None
        self.transaction: Optional[Callable[..., Transaction]] = None

    async def connect(self) -> None:
        """Establish a connection to the database with retry logic."""

        retries = 0
        while retries < self.max_retries:
            try:
                self.database = Database(
                    self.db_uri,
                    min_size=2,
                    max_size=5,
                    statement_cache_size=0,
                )
                await self.database.connect()

                if self.conn_type == ConnectionType.WRITE:
                    self.transaction = self.database.transaction

                return
            except Exception as e:  # pragma: no cover - network failures
                print_red(f"Async connection failed (attempt {retries + 1}): {e}")
                retries += 1
                await asyncio.sleep(self.retry_delay)
        raise Exception(f'Failed to connect connection "{self.conn_name}" to the database after multiple retries.')
    
    @async_sql_logger
    async def fetch_one(self, query: str, values: Optional[Dict[str, Any]] = None) -> Optional[Record]:
        """Fetch a single record from the database."""

        values = values or {}
        return await self.database.fetch_one(query=query, values=values)
    
    @async_sql_logger
    async def fetch_all(self, query: str, values: Optional[Dict[str, Any]] = None) -> List[Record]:
        """Fetch multiple records from the database."""

        values = values or {}
        return await self.database.fetch_all(query=query, values=values)

    @async_sql_logger
    async def execute(self, query: str, values: Optional[Dict[str, Any]] = None) -> Any:
        """Execute a query with optional values."""
        values = values or {}
        try:
            result = await self.database.execute(query=query, values=values)
        except Exception as e:
            raise e
        return result

    @async_sql_logger
    async def execute_many(self, query: str, list_of_values: List[Dict[str, Any]]) -> None:
        """Execute a query for multiple sets of values."""
        try:
            result = await self.database.execute_many(query=query, values=list_of_values)
        except Exception as e:
            raise e
        return result

    async def close(self) -> None:
        """Close the database connection if it exists."""

        if self.database:
            await self.database.disconnect()

    def __str__(self) -> str:
        return f'Connection {self.conn_name} [{self.conn_type.value}]'
