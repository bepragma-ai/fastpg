# Basic Usage

This example uses the core `Category` and `Product` fields from `test_project`.
Configure FastPG and create the matching database tables first. Run the async
snippets in an async function or the [test-project shell](../getting-started.md#8-run-the-tests).

```python
from datetime import datetime
from enum import Enum

from fastpg import DatabaseModel, JsonData


class Category(DatabaseModel):
    id: int | None = None
    name: str
    description: str

    class Meta:
        db_table = "categories"
        primary_key = "id"
        auto_generated_fields = ["id"]


class Product(DatabaseModel):
    class OfferTypes(str, Enum):
        PERCENTAGE = "percent"
        FIXED = "fixed"

    id: int | None = None
    sku: str
    name: str
    category_id: int | None = None
    price: float
    stock_quantity: int
    properties: JsonData = {}
    has_offer: bool
    offer_type: OfferTypes | None = None
    offer_expires_at: datetime | None = None

    class Meta:
        db_table = "products"
        primary_key = "id"
        auto_generated_fields = ["id"]
```

Create and fetch:

```python
category = await Category.async_queryset.create(
    name="Accessories",
    description="Clothing and accessories",
)
product = await Product.async_queryset.create(
    sku="SKU-1",
    name="Cap",
    category_id=category.id,
    price=15.0,
    stock_quantity=10,
    properties={"color": "black"},
    has_offer=False,
)

same_product = await Product.async_queryset.using("default").get(id=product.id)
products = await Product.async_queryset.using("default").all()
```

Bulk upsert:

The database must have a unique constraint or index on `sku`, as the test project does.

```python
from fastpg import OnConflict

payload = [
    {
        "sku": "SKU-1",
        "name": "Cap",
        "category_id": category.id,
        "price": 15.0,
        "stock_quantity": 10,
        "properties": {"color": "black"},
        "has_offer": False,
    },
    {
        "sku": "SKU-2",
        "name": "Tee",
        "category_id": category.id,
        "price": 20.0,
        "stock_quantity": 8,
        "properties": {"size": "L"},
        "has_offer": False,
    },
]

product_ids = await Product.async_queryset.bulk_create(
    payload,
    on_conflict=OnConflict.UPDATE,
    conflict_target=["sku"],
    update_fields=["name", "category_id", "price", "stock_quantity"],
    return_pks=True,
)
```

`product_ids` contains primary-key values for both inserted and updated products.
Omit `return_pks=True` when you do not need the keys; the call then returns `None`.

Update fields in place:

```python
await Product.async_queryset.filter(id=product.id).update(stock_quantity__add=5)
await Product.async_queryset.filter(id=product.id).update(properties__jsonb_set__color="blue")
```
