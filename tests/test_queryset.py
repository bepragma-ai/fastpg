import pytest
from typing import Optional
from unittest.mock import AsyncMock

from asyncpg import ForeignKeyViolationError as PostgresForeignKeyViolationError

from fastpg import DatabaseError, ForeignKeyViolationError
from fastpg.constants import ConnectionType, OnConflict, ReturnType
from fastpg.core import AsyncRawQuery, DatabaseModel
from fastpg.fastpg import FastPG, register_fastpg
from fastpg.errors import (
    DoesNotExist,
    MultipleRecordsFound,
    NothingToCreateError,
    UnsupportedOperatorError,
    UnrestrictedUpdateError,
    UnrestrictedDeleteError,
)
from fastpg.utils import Relation


class FakeReadConnection:
    def __init__(self, records):
        self.records = records
        self.last_query = None
        self.last_values = None

    async def fetch_all(self, query, values=None):
        self.last_query = query
        self.last_values = values or {}
        return self.records


class FakeWriteConnection:
    def __init__(self, result=1):
        self.result = result
        self.last_query = None
        self.last_values = None

    async def execute(self, query, values=None):
        self.last_query = query
        self.last_values = values or {}
        return self.result

    async def execute_many(self, query, list_of_values):
        self.last_query = query
        self.last_values = list_of_values
        return None


class FakeConnManager:
    def __init__(self, read_conn, write_conn):
        self.read_conn = read_conn
        self.write_conn = write_conn
        self.transaction = None

    def db_for_read(self):
        return self.read_conn

    def db_for_write(self):
        return self.write_conn

    def get_db_conn(self, name):
        if name == "read":
            return self.read_conn
        if name == "write":
            return self.write_conn
        raise KeyError(name)


class Profile(DatabaseModel):
    id: int
    bio: str

    class Meta:
        db_table = "profiles"
        primary_key = "id"


class Team(DatabaseModel):
    id: int
    name: str

    class Meta:
        db_table = "teams"
        primary_key = "id"


class User(DatabaseModel):
    id: int
    name: str
    profile_id: Optional[int] = None
    team_id: Optional[int] = None

    class Meta:
        db_table = "users"
        primary_key = "id"
        relations = {
            "profile": Relation(Profile, foreign_field="profile_id", related_name="profile"),
            "team": Relation(Team, foreign_field="team_id", related_name="team"),
        }


def _make_fastpg(read_records=None, write_result=1):
    instance = FastPG(
        databases={
            "read": {
                "TYPE": ConnectionType.READ,
                "USER": "user",
                "PASSWORD": "pass",
                "DB": "db",
                "HOST": "localhost",
                "PORT": 5432,
            },
            "write": {
                "TYPE": ConnectionType.WRITE,
                "USER": "user",
                "PASSWORD": "pass",
                "DB": "db",
                "HOST": "localhost",
                "PORT": 5432,
            },
        }
    )
    read_conn = FakeReadConnection(read_records or [])
    write_conn = FakeWriteConnection(write_result)
    instance.db_conn_manager = FakeConnManager(read_conn, write_conn)
    register_fastpg("default", instance)
    return instance


@pytest.mark.parametrize("operation", [
    pytest.param(lambda: User.async_queryset.create(id=1, name="A", profile_id=99), id="create"),
    pytest.param(lambda: User.async_queryset.bulk_create(
        values=[{"id": 1, "name": "A", "profile_id": 99}],
        on_conflict=OnConflict.DO_NOTHING,
    ), id="bulk_create"),
    pytest.param(lambda: User.async_queryset.filter(id=1).update(profile_id=99), id="queryset_update"),
    pytest.param(lambda: Profile.async_queryset.filter(id=99).delete(), id="queryset_delete"),
    pytest.param(lambda: User(id=1, name="A", profile_id=99).save(), id="model_save"),
    pytest.param(lambda: Profile(id=99, bio="A").delete(), id="model_delete"),
    pytest.param(lambda: AsyncRawQuery("DELETE FROM profiles WHERE id=:id").execute(
        {"id": 99},
    ), id="raw_execute"),
    pytest.param(lambda: AsyncRawQuery("DELETE FROM profiles WHERE id=:id").execute_many(
        [{"id": 99}],
    ), id="raw_execute_many"),
])
@pytest.mark.asyncio
async def test_write_translates_foreign_key_violation(operation, monkeypatch):
    instance = _make_fastpg()
    original = PostgresForeignKeyViolationError("foreign key constraint failed")
    connection = instance.db_conn_manager.write_conn
    monkeypatch.setattr(connection, "execute", AsyncMock(side_effect=original))
    monkeypatch.setattr(connection, "execute_many", AsyncMock(side_effect=original))

    with pytest.raises(ForeignKeyViolationError) as caught:
        await operation()

    assert isinstance(caught.value, DatabaseError)
    assert caught.value.sqlstate == "23503"
    assert str(caught.value) == "(SQLSTATE 23503): foreign key constraint failed"
    assert caught.value.message == str(caught.value)
    assert caught.value.__context__ is original


@pytest.mark.asyncio
async def test_get_raises_when_missing():
    _make_fastpg(read_records=[])
    with pytest.raises(DoesNotExist):
        await User.async_queryset.get(id=1)


@pytest.mark.asyncio
async def test_get_returns_single_instance():
    _make_fastpg(read_records=[{"id": 1, "name": "A", "profile_id": None}])
    result = await User.async_queryset.get(id=1)
    assert isinstance(result, User)
    assert result.name == "A"


@pytest.mark.asyncio
async def test_get_raises_when_multiple():
    _make_fastpg(read_records=[{"id": 1, "name": "A"}, {"id": 2, "name": "B"}])
    with pytest.raises(MultipleRecordsFound):
        await User.async_queryset.get(id__in=[1, 2])


@pytest.mark.asyncio
async def test_filter_returns_dicts_with_return_as():
    _make_fastpg(read_records=[{"id": 1, "name": "A"}])
    result = await User.async_queryset.filter(id=1).return_as(ReturnType.DICT)
    assert result == [{"id": 1, "name": "A"}]


@pytest.mark.asyncio
async def test_count_returns_value():
    _make_fastpg(read_records=[{"count": 3}])
    result = await User.async_queryset.count()
    assert result == 3


@pytest.mark.asyncio
async def test_update_requires_where_clause():
    _make_fastpg()
    with pytest.raises(UnrestrictedUpdateError):
        User.async_queryset.update(name="Bob")


@pytest.mark.asyncio
async def test_update_renders_jsonb_and_arithmetic_ops():
    class UpdateModel(User):
        score: int = 0
        data: dict = {}
        info: dict = {}

    instance = _make_fastpg()
    queryset = UpdateModel.async_queryset.filter(id=1).update(
        score__add=1,
        data__jsonb={"a": 1},
        info__jsonb_set__key="value",
    )
    updated = await queryset
    assert updated == 1
    query = instance.db_conn_manager.write_conn.last_query
    values = instance.db_conn_manager.write_conn.last_values
    assert "score=(score) + :set_score_0" in query
    assert "data=:set_data_1" in query
    assert "info=jsonb_set(info, CAST(:path_info_2 AS text[]), :set_info_2, true)" in query
    assert values['set_score_0'] == 1
    assert values['set_data_1'] == '{"a": 1}'
    assert values['set_info_2'] == '"value"'
    assert values['path_info_2'] == ['key']


@pytest.mark.asyncio
async def test_update_rejects_invalid_operator():
    _make_fastpg()
    with pytest.raises(UnsupportedOperatorError):
        User.async_queryset.filter(id=1).update(name__bogus="x")


@pytest.mark.asyncio
async def test_delete_requires_where_clause():
    _make_fastpg()
    with pytest.raises(UnrestrictedDeleteError):
        User.async_queryset.delete()


@pytest.mark.asyncio
async def test_bulk_create_requires_values():
    _make_fastpg()
    with pytest.raises(NothingToCreateError):
        await User.async_queryset.bulk_create(values=[], on_conflict=None)


@pytest.mark.asyncio
async def test_select_related_hydrates_related_object():
    records = [
        {
            "t_id": 1,
            "t_name": "A",
            "t_profile_id": 10,
            "t_team_id": None,
            "r_id": 10,
            "r_bio": "bio",
        }
    ]
    _make_fastpg(read_records=records)
    result = await User.async_queryset.select_related("profile").get(id=1)
    assert isinstance(result.profile, Profile)
    assert result.profile.bio == "bio"


@pytest.mark.asyncio
async def test_select_related_hydrates_multiple_related_objects():
    records = [{
        "t_id": 1,
        "t_name": "A",
        "t_profile_id": 10,
        "t_team_id": 20,
        "r_id": 10,
        "r_bio": "bio",
        "r1_id": 20,
        "r1_name": "Core",
    }]
    instance = _make_fastpg(read_records=records)

    result = await (
        User.async_queryset
        .select_related("profile", "team")
        .filter_related(profile__bio="bio", team__name="Core")
        .get(id=1)
    )

    assert isinstance(result.profile, Profile)
    assert isinstance(result.team, Team)
    assert result.team.name == "Core"
    assert "LEFT JOIN profiles r" in instance.db_conn_manager.read_conn.last_query
    assert "LEFT JOIN teams r1" in instance.db_conn_manager.read_conn.last_query
    assert "r.bio =" in instance.db_conn_manager.read_conn.last_query
    assert "r1.name =" in instance.db_conn_manager.read_conn.last_query


@pytest.mark.asyncio
async def test_queryset_descriptor_preserves_subclasses_and_stays_out_of_fields():
    from fastpg import AsyncQuerySet

    class Admin(User):
        role: str = "admin"

    _make_fastpg(read_records=[{"id": 1, "name": "Ada"}])
    first = Admin.async_queryset
    assert first is not Admin.async_queryset
    assert first.Model is Admin
    assert User.async_queryset.Model is User
    assert "async_queryset" not in Admin.model_fields
    assert "Meta" not in Admin.model_fields
    admin = await first.get(id=1)
    assert isinstance(admin, Admin)
    assert admin.async_queryset.Model is Admin
    assert AsyncQuerySet[Admin](Admin).Model is Admin
