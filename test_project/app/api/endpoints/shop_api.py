from typing import Optional, List, Dict, Any, Optional
from datetime import datetime, timedelta
import uuid

from fastapi import APIRouter, Request, Response, Body, HTTPException

from fastpg import (
    OrderBy,
    Prefetch,
    ReturnType,
    OnConflict,
    Transaction,
    AsyncPaginator,
    AsyncRawQuery,
    InClauseParam,
    DoesNotExist,
    DuplicateKeyDatabaseError,
)

from app.schemas.shop import (
    Category,
    Product,
    Customer,
    Order,
    OrderItem,
    Location,
    Department,
    Employee,
    Coupon,
)

import pytz
IST_TZ = pytz.timezone("Asia/Kolkata")


router = APIRouter()


def censor_token_serializer(employees:List[Employee]) -> List[Employee]:
    for employee in employees:
        employee.secret_token = employee.get_censored_secret_token()
        if employee.department and employee.department.code:
            employee.department.code = '*' * len(employee.department.code)
    return employees


@router.get('/employees', status_code=200)
async def get_employees(
    response:Response,
    department:Optional[str] = None,
    location:Optional[str] = None,
    salary:Optional[float] = None,
    page:int=1,
    page_size:int=25,
):
    employees = Employee.async_queryset.select_related('department', 'location').all()
    if salary:
        employees = employees.filter(salary__gte=salary)
    if department:
        employees = employees.filter_related(department__name=department)
    if location:
        employees = employees.filter_related(location__office__icontains=location)
    paginator = AsyncPaginator(
        queryset=employees.order_by(salary=OrderBy.DESCENDING),
        page_size=page_size,
        serializer=censor_token_serializer)
    return await paginator.get_page(
        page=page, context={'foo': 'Just some random data to pass to the paginator'})


@router.get('/employee', status_code=200)
async def get_employee(
    response:Response,
    id:int,
):
    employee = await Employee.async_queryset.select_related('department', 'location').get(id=id)
    return censor_token_serializer([employee])[0]


@router.post('/employee/create', status_code=200)
async def create_employee(
    request:Request,
    response:Response,
):
    data = await request.json()
    department = data.pop('department')
    location = data.pop('location')
    async with Transaction.atomic():
        department = await Department.async_queryset.create(**department)
        location = await Location.async_queryset.create(**location)
        employee = await Employee.async_queryset.create(
            department_id=department.id,
            location_id=location.id,
            **data)

    return await Employee.async_queryset.select_related('department', 'location').get(
        id=employee.id).return_as(ReturnType.DICT)


@router.get('/locations', status_code=200)
async def get_locations(
    response:Response,
    id:Optional[int] = None,
    salary:Optional[float] = None
):
    if salary:
        query = Location.async_queryset.columns('id', 'office', 'address').prefetch_related(
            Prefetch('employees', Employee.async_queryset.filter(salary__gt=salary))
        )
    else:
        query = Location.async_queryset.columns('id', 'office', 'address').prefetch_related(
            Prefetch('employees', Employee.async_queryset.all())
        )
    if id:
        return await query.filter(id=id).return_as(ReturnType.DICT)
    else:
        return await query.all().return_as(ReturnType.DICT)


@router.get('/location', status_code=200)
async def get_location(
    response:Response,
    id:int,
):
    
    location = await Location.async_queryset.prefetch_related(
        Prefetch('employees', Employee.async_queryset.all())
    ).get(id=id).return_as(ReturnType.DICT)
    return location


@router.get('/departments', status_code=200)
async def get_departments(
    response:Response,
):
    departments = await Department.async_queryset.prefetch_related(
        Prefetch('employees', Employee.async_queryset.all())
    ).all().return_as(ReturnType.DICT)
    return departments


@router.get('/department', status_code=200)
async def get_department(
    response:Response,
    id:int,
):
    departments = await Department.async_queryset.prefetch_related(
        Prefetch('employees', Employee.async_queryset.filter(salary__gte=0))
    ).get(id=id).return_as(ReturnType.MODEL_INSTANCE)
    return departments


@router.post('/department/create', status_code=200)
async def create_department_with_employees(
    request:Request,
    response:Response,
):
    data = await request.json()
    department_data = data['department']
    employees_data = data['employees']

    async def __create_without_txn(department_data, employees_data):
        # Only department gets created if this function has errors
        department = await Department.async_queryset.create(**department_data)
        for emp in employees_data:
            emp['department_id'] = department.id  # Comment this line to create an error mid txn
            await Employee.async_queryset.create(**emp)
        return department

    async def __create_with_txn(department_data, employees_data):
        async with Transaction.atomic():
            department = await Department.async_queryset.create(**department_data)
            for emp in employees_data:
                emp['department_id'] = department.id  # Comment this line to create an error mid txn
                await Employee.async_queryset.create(**emp)
            return department
    
    @Transaction.decorator()
    async def __create_with_decorator_txn(department_data, employees_data):
        department = await Department.async_queryset.create(**department_data)
        for emp in employees_data:
            emp['department_id'] = department.id  # Comment this line to create an error mid txn
            await Employee.async_queryset.create(**emp)
        return department
    
    async def __create_with_try_catch_txn(department_data, employees_data):
        transaction = await Transaction.start()
        try:
            department = await Department.async_queryset.create(**department_data)
            for emp in employees_data:
                emp['department_id'] = department.id  # Comment this line to create an error mid txn
                await Employee.async_queryset.create(**emp)
        except Exception as e:
            await transaction.rollback()
            raise e
        else:
            await transaction.commit()
        return department
    
    # department = await __create_without_txn(department_data, employees_data)
    # department = await __create_with_txn(department_data, employees_data)
    # department = await __create_with_decorator_txn(department_data, employees_data)
    department = await __create_with_try_catch_txn(department_data, employees_data)

    return await Department.async_queryset.prefetch_related(
        Prefetch('employees', Employee.async_queryset.all())
    ).get(id=department.id).return_as(ReturnType.DICT)


@router.delete('/department', status_code=200)
async def delete_department(
    name:str,
    response:Response,
):
    department = await Department.async_queryset.get(name=name)
    transaction = await Transaction.start()
    try:
        await Employee.async_queryset.filter(department_id=department.id).delete()
        await department.delete()
    except Exception as e:
        await transaction.rollback()
        raise e
    else:
        await transaction.commit()
    return {}


@router.post('/department/update', status_code=200)
async def update_department(
    name:str,
    request:Request,
    response:Response,
):
    data = await request.json()
    department = await Department.async_queryset.get(name=name)
    department.location = data['location']
    await department.save()
    return department


@router.get('/products', status_code=200)
async def get_products(
    response:Response,
    id:int|None=None,
):
    if id:
        return await Product.async_queryset.get(id=id)
    return await Product.async_queryset.using('default').all().order_by(id=OrderBy.ASCENDING)


@router.get('/products/categories', status_code=200)
async def get_categories(
    response:Response,
):
    return await Category.async_queryset.all()


@router.post('/products', status_code=200)
async def create_products_in_bulk(
    request:Request,
    response:Response,
):
    pks = None
    products_batch = await request.json()
    # await Product.async_queryset.bulk_create(
    #     products_batch, on_conflict=OnConflict.DO_NOTHING)
    # await Product.async_queryset.bulk_create(
    #     products_batch, on_conflict=OnConflict.UPDATE,
    #     conflict_target=['sku'],
    #     update_fields=['name', 'category_id', 'price', 'stock_quantity'])
    pks = await Product.async_queryset.bulk_create(
        products_batch, on_conflict=OnConflict.UPDATE,
        conflict_target=['sku'],
        update_fields=['name', 'category_id', 'price', 'stock_quantity'],
        skip_validations=False,
        return_pks=True)
    # pks = await Product.async_queryset.bulk_create(
    #     products_batch, on_conflict=OnConflict.DO_NOTHING,
    #     return_pks=True)
    return {'pks': pks}


@router.post('/products/update-or-create', status_code=200)
async def update_or_create_product(
    request:Request,
    response:Response,
):
    data = await request.json()
    
    id = data['id']
    sku = data['sku']
    del data['id']
    del data['sku']

    try:
        product, created = await Product.async_queryset.update_or_create(
            id=id, sku=sku,
            defaults=data)
    except DuplicateKeyDatabaseError as e:
        raise HTTPException(
            status_code=400, detail=e.message)
    return {
        'product': product,
        'created': created
    }
    

@router.post('/products/update-stock-qtty', status_code=200)
async def update_product_stock_qtty(
    request:Request,
):
    data = await request.json()
    product_id = data['product_id']
    quick_action = data['quick_action']  # Options None, "add", "sub", "mul", "div"
    value = data['value']

    # Demonstrating update suffixes
    if quick_action == 'add':
        updated = await Product.async_queryset.filter(id=product_id).update(stock_quantity__add=value)
    elif quick_action == 'sub':
        updated = await Product.async_queryset.filter(id=product_id).update(stock_quantity__sub=value)
    elif quick_action == 'mul':
        updated = await Product.async_queryset.filter(id=product_id).update(stock_quantity__mul=value)
    elif quick_action == 'div':
        updated = await Product.async_queryset.filter(id=product_id).update(stock_quantity__div=value)
    else:
        updated = await Product.async_queryset.filter(id=product_id).update(stock_quantity=value)
    return {'updated': updated}


@router.post('/products/update-properties', status_code=200)
async def update_product_properties(
    request:Request,
):
    data = await request.json()
    product_id = data['product_id']
    action = data['action']  # Options: "set_key", "remove_key", "reset"
    value = data['value']

    if action == 'set_key':
        key = data['key']
        update_vals = {}
        update_vals[f'properties__jsonb_set__{key}'] = value
        updated = await Product.async_queryset.filter(id=product_id).update(**update_vals)
    elif action == 'remove_key':
        key = data['key']
        updated = await Product.async_queryset.filter(id=product_id).update(properties__jsonb_remove=key)
    elif action == 'reset':
        updated = await Product.async_queryset.filter(id=product_id).update(properties__jsonb=value)
    return {'updated': updated}


@router.post('/products/update-offer', status_code=200)
async def update_product_offer(
    request:Request,
):
    data = await request.json()
    product_id = data['product_id']
    action = data['action']  # Options: "reset", "extend", "shorten"
    value = data['value']

    if action == 'reset':
        updated = await Product.async_queryset.filter(id=product_id).update(
            has_offer=True,
            offer_type=Product.OfferTypes.PERCENTAGE,
            offer_expires_at=datetime.now().astimezone(IST_TZ) + timedelta(days=value))
    elif action == 'extend':
        updated = await Product.async_queryset.filter(id=product_id, offer_expires_at__isnull=False).update(
            has_offer=True,
            offer_type=Product.OfferTypes.PERCENTAGE,
            offer_expires_at__add_time=value)
    elif action == 'shorten':
        updated = await Product.async_queryset.filter(id=product_id, offer_expires_at__isnull=False).update(
            has_offer=True,
            offer_type=Product.OfferTypes.PERCENTAGE,
            offer_expires_at__sub_time=value)
    return {'updated': updated}


@router.get('/customers', status_code=200)
async def get_customers(
    response:Response,
):
    return await Customer.async_queryset.all()


@router.post('/orders/create', status_code=200)
async def create_order(
    request:Request,
):
    data = await request.json()
    async with Transaction.atomic():
        order = await Order.async_queryset.create(
            customer_id=data['customer_id'],
            order_date=data['order_date'],
            total_amount=data['total_amount'],
            status=data['status'])
        await OrderItem.async_queryset.bulk_create([{
                'order_id': order.id,
                'product_id': item['product_id'],
                'quantity': item['quantity'],
                'unit_price': item['unit_price']} for item in data['order_items']],
            on_conflict=OnConflict.DO_NOTHING)
    return {'order_id': order.id}


@router.post('/orders/{order_id}/items/update', status_code=200)
async def add_order_items(
    order_id:int,
    request:Request,
):
    try:
        order = await Order.async_queryset.get(id=order_id)
    except DoesNotExist:
        raise HTTPException(
            status_code=404, detail=f'Order does not exist')

    data = await request.json()
    await OrderItem.async_queryset.bulk_create([{
            'order_id': order.id,
            'product_id': item['product_id'],
            'quantity': item['quantity'],
            'unit_price': item['unit_price']} for item in data['order_items']],
        on_conflict=OnConflict.UPDATE,
        conflict_target=['order_id', 'product_id'],
        update_fields=['quantity', 'unit_price'])
    return {}


@router.get('/orders', status_code=200)
async def get_orders(
    response:Response,
):
    return await Order.async_queryset.prefetch_related(
        Prefetch('line_items', OrderItem.async_queryset.select_related('product').all())
    ).all().order_by(id=OrderBy.DESCENDING)


@router.post('/orders/by-ids', status_code=200)
async def get_orders_by_ids(
    response:Response,
    order_ids:List[int] = Body(..., embed=True),
    customer_ids:List[int] = Body(..., embed=True),
    total_amount:int = Body(..., embed=True),
):
    query = AsyncRawQuery(
        query=f"""
            SELECT * FROM {Order.Meta.db_table}
            WHERE
                id IN (:order_ids)
                AND customer_id IN (:customer_ids)
                AND total_amount >= :total_amount;""")
    return await query.fetch(values={
        'total_amount': total_amount,
        'customer_ids': InClauseParam(customer_ids),
        'order_ids': InClauseParam(order_ids)})


@router.get('/order', status_code=200)
async def get_order(
    response:Response,
    id:int,
):
    try:
        order = await Order.async_queryset.prefetch_related(
            Prefetch('line_items', OrderItem.async_queryset.select_related('product').all())
        ).get(id=id)
    except DoesNotExist:
        raise HTTPException(
            status_code=404, detail=f'Order does not exist')
    return order


@router.get('/order-item', status_code=200)
async def get_order_item(
    response:Response,
    id:int,
):
    try:
        # order = await OrderItem.async_queryset.select_related('order', 'product').get(id=id)
        order = await OrderItem.async_queryset.select_related('order', 'product').all().filter_related(order__status='completed', product__price__lte=999)
    except DoesNotExist:
        raise HTTPException(
            status_code=404, detail=f'Order does not exist')
    return order


@router.get('/coupons/all', status_code=200)
async def get_all_coupons(
    response:Response,
):
    return await Coupon.async_queryset.all()


@router.post('/coupons/get_or_create', status_code=200)
async def get_or_create_coupon(
    coupon:Coupon,
    response:Response,
):
    coupon, created = await Coupon.async_queryset.get_or_create(
        code=coupon.code,
        defaults={
            'unique_id': coupon.unique_id,
            'value': coupon.value,
            'value_type': coupon.value_type
        })
    return {
        'coupon': coupon,
        'newly_created': created
    }


@router.post('/coupons/update', status_code=200)
async def update_coupon(
    coupon_code:str,
    response:Response,
):
    try:
        coupon = await Coupon.async_queryset.get(code=coupon_code)
    except DoesNotExist:
        raise HTTPException(
            status_code=404, detail=f'Coupon does not exist')
    
    coupon.unique_id = uuid.uuid4()
    coupon.value = 250
    coupon.value_type = Coupon.CouponTypes.FIXED
    coupon.properties['unique_id'] = coupon.unique_id

    await coupon.save()
    return coupon
