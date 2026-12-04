from unittest.mock import AsyncMock, Mock

import pytest

from fastpg import AsyncRawQuery, ConnectionType, DatabaseModel, Transaction, create_fastpg
from fastpg.errors import InvalidConnectionNameError


@pytest.fixture
async def external_databases(monkeypatch):
    # Keep real databases routing/transactions; replace only the asyncpg pools.
    pools = {}

    async def create_pool(**kwargs):
        connection = Mock(
            fetch=AsyncMock(return_value=[{"id": 1}]),
            fetchval=AsyncMock(return_value=1),
            execute=AsyncMock(),
            transaction=Mock(return_value=AsyncMock()),
        )
        pool = Mock(
            acquire=AsyncMock(return_value=connection),
            release=AsyncMock(),
            close=AsyncMock(),
        )
        pools[kwargs["database"]] = pool
        return pool

    monkeypatch.setattr("asyncpg.create_pool", create_pool)
    base = dict(USER="user", PASSWORD="pass", HOST="localhost", PORT=5432)
    instance = create_fastpg(databases={
        name: dict(base, DB=name, TYPE=kind)
        for name, kind in (
            ("read", ConnectionType.READ),
            ("write", ConnectionType.WRITE),
            ("legacy", ConnectionType.EXTERNAL),
            ("other", ConnectionType.EXTERNAL),
        )
    })
    manager = instance.db_conn_manager
    await manager.connect_all()
    yield manager, pools
    await manager.close_all()
    for pool in pools.values():
        pool.close.assert_awaited_once()


async def test_external_lifecycle_and_default_routing(external_databases):
    manager, pools = external_databases
    assert set(pools) == {"read", "write", "legacy", "other"}
    assert manager.read_conn_names == ["read"]
    assert manager.db_for_read() is manager.connections["read"]
    assert manager.db_for_write() is manager.connections["write"]
    assert manager.transaction == manager.connections["write"].database.transaction
    await AsyncRawQuery("SELECT :id").fetch({"id": 1})
    await AsyncRawQuery("SELECT :id").execute({"id": 1})
    pools["read"].acquire.return_value.fetch.assert_awaited_once_with("SELECT $1", 1)
    pools["write"].acquire.return_value.fetchval.assert_awaited_once_with("SELECT $1", 1)
    for name in ("legacy", "other"):
        pools[name].acquire.assert_not_awaited()


@pytest.mark.parametrize("name", ["legacy", "other"])
async def test_raw_queries_use_selected_external_database(external_databases, name):
    _, pools = external_databases
    raw = AsyncRawQuery("SELECT :id", using="read", external_conn_name=name)
    assert await raw.fetch({"id": 1}) == [{"id": 1}]
    assert await raw.execute({"id": 2}) == 1
    await raw.execute_many([{"id": 3}, {"id": 4}])
    connection = pools[name].acquire.return_value
    connection.fetch.assert_awaited_once_with("SELECT $1", 1)
    connection.fetchval.assert_awaited_once_with("SELECT $1", 2)
    assert [call.args for call in connection.execute.await_args_list] == [
        ("SELECT $1", 3), ("SELECT $1", 4),
    ]
    for other_name, pool in pools.items():
        if other_name != name:
            pool.acquire.assert_not_awaited()


@pytest.mark.parametrize("name", ["missing", "read", "write"])
async def test_invalid_external_names_raise(external_databases, name):
    with pytest.raises(InvalidConnectionNameError) as exc:
        AsyncRawQuery("SELECT 1", external_conn_name=name)
    assert exc.value.conn_name == name


async def test_external_connections_require_explicit_raw_access(external_databases):
    class Customer(DatabaseModel):
        id: int

        class Meta:
            db_table = "customers"
            primary_key = "id"

    manager, _ = external_databases
    for operation in (
        lambda: manager.get_db_conn("legacy"),
        lambda: Customer.async_queryset.using("legacy"),
        lambda: AsyncRawQuery("SELECT 1", using="legacy"),
    ):
        with pytest.raises(InvalidConnectionNameError):
            operation()


@pytest.mark.parametrize("outcome", ["commit", "rollback", "external_error", "caught_error"])
async def test_external_queries_do_not_join_primary_transaction(external_databases, outcome):
    manager, pools = external_databases
    primary = pools["write"].acquire.return_value
    external = pools["legacy"].acquire.return_value
    transaction = primary.transaction.return_value
    raw = AsyncRawQuery("SELECT :id", external_conn_name="legacy")
    if outcome in ("external_error", "caught_error"):
        external.fetch.side_effect = RuntimeError("external query failed")

    async def run():
        async with Transaction.atomic():
            primary_connection = manager.connections["write"].database._connection
            await AsyncRawQuery("SELECT 1").execute({})
            try:
                await raw.fetch({"id": 1})
            except RuntimeError:
                if outcome != "caught_error":
                    raise
            await raw.execute({"id": 2})
            await raw.execute_many([{"id": 3}])
            assert manager.connections["write"].database._connection is primary_connection
            transaction.commit.assert_not_awaited()
            transaction.rollback.assert_not_awaited()
            await AsyncRawQuery("SELECT 1").execute({})
            if outcome == "rollback":
                raise RuntimeError("primary transaction failed")

    if outcome in ("rollback", "external_error"):
        with pytest.raises(RuntimeError, match="failed"):
            await run()
        transaction.rollback.assert_awaited_once()
        transaction.commit.assert_not_awaited()
    else:
        await run()
        transaction.commit.assert_awaited_once()
        transaction.rollback.assert_not_awaited()
    transaction.start.assert_awaited_once()
    external.transaction.assert_not_called()
    primary.transaction.assert_called_once()
    pools["write"].acquire.assert_awaited_once()
    pools["write"].release.assert_awaited_once_with(primary)
    assert manager.connections["write"].database._connection is None
    assert manager.external_connections["legacy"].database._connection is None
    assert pools["legacy"].acquire.await_count == pools["legacy"].release.await_count
