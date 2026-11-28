"""
FastPG - Lightweight async ORM for PostgreSQL and FastAPI
"""
try:
    from ._version import __version__
except ImportError:
    # Fallback for development
    __version__ = "0.0.0.dev0"

__author__ = "Eshan Das"
__email__ = "eshan@logisy.tech"


from .constants import ConnectionType
from .constants import OrderBy
from .constants import OnConflict
from .constants import ReturnType

from .utils import Prefetch
from .utils import Relation
from .utils import Q
from .utils import InClauseParam

from .fields import (
    JsonData,
    json_str_to_dict,
    serialize_json_data,
    validate_json_data,
)

from .paginator import Page, PaginationMetadata
from .paginator import AsyncPaginator
from .paginator import RawQueryAsyncPaginator

from .errors import (
    InvalidConnectionNameError,
    DatabaseError,
    DuplicateKeyDatabaseError,
    ForeignKeyViolationError,
    DoesNotExist,
    MultipleRecordsFound,
    UnsupportedOperatorError,
    MultipleRecordsFound,
)

from .core import (
    get_database_model_by_uri,
    DatabaseModel,
    AsyncQuerySet,
    AsyncRawQuery,
    queryset_property,
    Transaction,
)

from .fastpg import (
    create_fastpg,
    register_fastpg,
    get_fastpg,
    set_current_fastpg,
    DBConnectionManager,
    DatabaseConfig,
    QueryLoggerConfig,
)


__all__ = [
    "create_fastpg",
    "register_fastpg",
    "get_fastpg",
    "set_current_fastpg",
    "DBConnectionManager",
    "DatabaseConfig",
    "QueryLoggerConfig",
    "Page",
    "PaginationMetadata",
    "ConnectionType",
    "OrderBy",
    "OnConflict",
    "ReturnType",
    "Prefetch",
    "Relation",
    "Q",
    "InClauseParam",
    "get_database_model_by_uri",
    "DatabaseModel",
    "AsyncQuerySet",
    "AsyncRawQuery",
    "queryset_property",
    "Transaction",
    "JsonData",
    "json_str_to_dict",
    "serialize_json_data",
    "validate_json_data",
    "AsyncPaginator",
    "RawQueryAsyncPaginator",
    "InvalidConnectionNameError",
    "DatabaseError",
    "DuplicateKeyDatabaseError",
    "ForeignKeyViolationError",
    "DoesNotExist",
    "MultipleRecordsFound",
    "MultipleRecordsFound",
    "UnsupportedOperatorError",
]
