# Errors

FastPG defines explicit exception classes in `fastpg.errors`.

## Configuration And Connection

- `ReadConnectionNotAvailableError`
- `MultipleWriteConnectionsError`
- `InvalidConnectionNameError`
- `FastPGInstanceNotConfiguredError`
- `MalformedMetaError`
- `MalformedQuerysetError`

## Query Construction

- `InvalidINClauseValueError`
- `UnsupportedOperatorError`
- `InvalidRelatedFieldError`
- `InvalidPrefetchError`
- `InvalidDatabaseModelUriError`

`MalformedQuerysetError` also covers unsupported `lock_for_update()` combinations.
Query modifiers raise `ValueError` for unknown selected/updated/ordered fields,
invalid ordering directions, invalid limits or offsets, and empty `update()` calls.
Missing required arguments and incomplete `OnConflict.UPDATE` options raise `TypeError`.
Pydantic validation errors can occur while creating or hydrating models.

## Result Cardinality

- `DoesNotExist`
- `MultipleRecordsFound`

## Write And Pagination

- `NothingToCreateError`
- `UnrestrictedUpdateError`
- `UnrestrictedDeleteError`
- `InvalidPageError`

## Database Execution

- `DatabaseError`
- `DuplicateKeyDatabaseError`
- `ForeignKeyViolationError`

Driver errors with a SQLSTATE are wrapped in `DatabaseError`, exposing `.sqlstate`,
`.name`, and a formatted `.message`. Errors without a SQLSTATE propagate unchanged.

`DuplicateKeyDatabaseError` specializes unique-constraint failures (`23505`).
`ForeignKeyViolationError` specializes foreign-key constraint failures (`23503`),
such as referencing a missing parent or deleting a parent that still has children.
Both inherit from `DatabaseError` and are exported from `fastpg`.

Both specialized errors are raised by `create()`, `bulk_create()`, queryset
`update()` and `delete()`, model `save()` and `delete()`, and raw `execute()` and
`execute_many()`. Read paths wrap driver errors as `DatabaseError`. Deferred
constraints checked at transaction commit are outside these write handlers.

`ForeignKeyViolationError` exposes `.sqlstate`, `.table_name`, and `.message`.
Its message contains the SQLSTATE once, followed by the driver message.
`.table_name` is populated for `create()` and `bulk_create()`; the other write
paths currently set it to `None`.

```python
from fastpg import ForeignKeyViolationError

try:
    await Order.async_queryset.filter(id=order_id).update(customer_id=customer_id)
except ForeignKeyViolationError as exc:
    # Translate this to the error response used by your web framework.
    raise ValueError("The referenced customer does not exist") from exc
```

Catch `ForeignKeyViolationError` before `DatabaseError` when handling them
separately, since a `DatabaseError` handler also catches its subclasses.
