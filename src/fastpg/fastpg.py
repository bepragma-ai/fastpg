from __future__ import annotations
from contextvars import ContextVar
from datetime import tzinfo
from typing import Dict, Any, Optional, Type, Callable, List
from databases.core import Transaction
from typing_extensions import TypedDict
from urllib.parse import quote_plus
import random
import pytz

from .constants import (
    ConnectionType,
)

from .db import AsyncPostgresDBConnection

from .errors import (
    ReadConnectionNotAvailableError,
    MultipleWriteConnectionsError,
    InvalidConnectionNameError,
    FastPGInstanceNotConfiguredError,
)

from .print import print_green


class DatabaseConfig(TypedDict):
    TYPE: ConnectionType
    USER: str
    PASSWORD: str
    DB: str
    HOST: str
    PORT: int | str


class QueryLoggerConfig(TypedDict):
    TITLE: str
    LOG_QUERIES: bool


class DBConnectionManager:

    def __init__(
            self,
            databases_config:Optional[Dict[str, DatabaseConfig]]=None,
        ) -> None:
        self.databases_config: Dict[str, DatabaseConfig] = databases_config or {}
        self.databases: Dict[str, Any] = {}
        self.connections: Dict[str, AsyncPostgresDBConnection] = {}
        self.read_conn_names: List[str] = []
        self.write_conn_name: Optional[str] = None
        self.external_connections: Dict[str, AsyncPostgresDBConnection] = {}
        self.transaction: Optional[Callable[..., Transaction]] = None

        self.__create_connections()

    def __set_write_connection(self, conn_name:str) -> None:
        if self.write_conn_name is None:
            self.write_conn_name = conn_name
        else:
            raise MultipleWriteConnectionsError
    
    def __create_connections(self) -> None:
        for conn_name in self.databases_config:
            config = self.databases_config[conn_name]

            conn_type = config['TYPE']
            user = quote_plus(str(config['USER']))
            password = quote_plus(str(config['PASSWORD']))
            db = config['DB']
            host = config['HOST']
            port = config['PORT']

            if conn_type == ConnectionType.EXTERNAL:
                self.external_connections[conn_name] = AsyncPostgresDBConnection(
                    conn_name=conn_name,
                    conn_type=conn_type,
                    db_uri=f"postgresql+asyncpg://{user}:{password}@{host}:{port}/{db}")
                continue

            self.connections[conn_name] = AsyncPostgresDBConnection(
                conn_name=conn_name,
                conn_type=conn_type,
                db_uri=f"postgresql+asyncpg://{user}:{password}@{host}:{port}/{db}")
            
            if conn_type == ConnectionType.READ:
                self.read_conn_names.append(conn_name)
            elif conn_type == ConnectionType.WRITE:
                self.__set_write_connection(conn_name)
            else:
                raise ValueError(f'Invalid connection type {conn_type} for connection "{conn_name}". Must be one among: READ, WRITE, EXTERNAL')
            
        if len(self.read_conn_names) == 0:
            raise ReadConnectionNotAvailableError
    
    async def connect_all(self) -> None:
        for conn_name in self.connections:
            await self.connections[conn_name].connect()
            print_green(f'"{conn_name}" successfully connected...')
        self.transaction = self.connections[self.write_conn_name].transaction
        # Start all external connections
        for conn_name, conn in self.external_connections.items():
            await conn.connect()
            print_green(f'"{conn_name}" successfully connected...')

    async def close_all(self) -> None:
        for conn_name in self.connections:
            await self.connections[conn_name].close()
            print_green(f'"{conn_name}" successfully closed...')
        # Close all external connections
        for conn_name, conn in self.external_connections.items():
            await conn.close()
            print_green(f'"{conn_name}" successfully closed...')
    
    def get_db_conn(self, conn_name:str) -> AsyncPostgresDBConnection:
        try:
            return self.connections[conn_name]
        except KeyError:
            raise InvalidConnectionNameError(conn_name, list(self.connections))

    def db_for_read(self) -> AsyncPostgresDBConnection:
        conn_name = random.choice(self.read_conn_names)
        try:
            return self.connections[conn_name]
        except KeyError:
            raise InvalidConnectionNameError(conn_name, self.read_conn_names)

    def db_for_write(self) -> AsyncPostgresDBConnection:
        try:
            return self.connections[self.write_conn_name]
        except KeyError:
            raise InvalidConnectionNameError(self.write_conn_name, [self.write_conn_name or ''])

    def get_external_db_conn(self, conn_name:str) -> AsyncPostgresDBConnection:
        try:
            return self.external_connections[conn_name]
        except KeyError:
            raise InvalidConnectionNameError(conn_name, list(self.external_connections))


class FastPG:

    def __init__(
            self,
            databases:Optional[Dict[str, DatabaseConfig]]=None,
            tz_name:str='UTC',
            query_logger:Optional[QueryLoggerConfig]=None,
            db_conn_manager_class:Optional[Type[DBConnectionManager]]=None,
        ) -> None:
        self.tz_name = tz_name
        self.TZ: Optional[tzinfo] = None
        self.log_title: str = ''
        self.log_db_queries: bool = False
        self.db_conn_manager:DBConnectionManager

        if query_logger:
            self.log_title = query_logger['TITLE']
            self.log_db_queries = query_logger['LOG_QUERIES']
        self.__get_timezone()

        if db_conn_manager_class:
            self.db_conn_manager = db_conn_manager_class(databases or {})
        else:
            self.db_conn_manager = DBConnectionManager(databases or {})

    def __get_timezone(self) -> None:
        try:
            self.TZ = pytz.timezone(self.tz_name)
        except pytz.UnknownTimeZoneError:
            self.TZ = pytz.UTC


_FASTPG_REGISTRY: Dict[str, "FastPG"] = {}
_CURRENT_FASTPG_NAME:ContextVar[str] = ContextVar("fastpg_current_name", default="default")


def register_fastpg(name:str, instance:"FastPG") -> None:
    _FASTPG_REGISTRY[name] = instance


def create_fastpg(
        name:str="default",
        databases:Optional[Dict[str, DatabaseConfig]]=None,
        tz_name:str='UTC',
        query_logger:Optional[QueryLoggerConfig]=None,
        db_conn_manager_class:Optional[Type[DBConnectionManager]]=None,
    ) -> "FastPG":
    instance = FastPG(
        databases=databases,
        tz_name=tz_name,
        query_logger=query_logger,
        db_conn_manager_class=db_conn_manager_class)

    register_fastpg(name, instance)
    _CURRENT_FASTPG_NAME.set(name)

    return instance


def get_fastpg(name:Optional[str]=None) -> "FastPG":
    resolved_name = name or _CURRENT_FASTPG_NAME.get()
    try:
        return _FASTPG_REGISTRY[resolved_name]
    except KeyError:
        raise FastPGInstanceNotConfiguredError(resolved_name)


def set_current_fastpg(name:str) -> None:
    if name not in _FASTPG_REGISTRY:
        raise FastPGInstanceNotConfiguredError(name)
    _CURRENT_FASTPG_NAME.set(name)
