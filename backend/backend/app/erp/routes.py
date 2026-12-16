
from decimal import Decimal, ROUND_HALF_UP
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field


class OrderItemInput(BaseModel):
    product_id: UUID
    quantity: int = Field(gt=0)


class CreateOrderInput(BaseModel):
    customer_id: UUID
    items: list[OrderItemInput] = Field(min_length=1)


def build_router(get_db):
    router = APIRouter(prefix="/api")

    @router.get("/products")
    def get_products(db=Depends(get_db)):
        rows = db.execute("""
            SELECT p.id, p.name, p.description, p.category,
                   p.price, p.image_url, p.min_players,
                   p.max_players, p.min_age, p.play_time_minutes,
                   p.difficulty, p.mechanics, i.stock_quantity
            FROM products p
            JOIN inventory i ON i.product_id = p.id
            ORDER BY p.name
        """).fetchall()
        return [dict(row) for row in rows]

    @router.get("/products/{product_id}")
    def get_product(product_id: UUID, db=Depends(get_db)):
        row = db.execute("""
            SELECT p.*, i.stock_quantity
            FROM products p
            JOIN inventory i ON i.product_id = p.id
            WHERE p.id = %s
        """, (product_id,)).fetchone()

        if not row:
            raise HTTPException(404, "Product not found")

        return dict(row)

    @router.post("/orders")
    def create_order(request: CreateOrderInput, db=Depends(get_db)):
        customer = db.execute("""
            SELECT id, customer_group
            FROM customers
            WHERE id = %s
        """, (request.customer_id,)).fetchone()

        if not customer:
            raise HTTPException(404, "Customer not found")

        quantities = {}
        for item in request.items:
            quantities[item.product_id] = (
                quantities.get(item.product_id, 0) + item.quantity
            )

        total = Decimal("0.00")
        order_items = []

        for product_id, quantity in quantities.items():
            product = db.execute("""
                SELECT id, price
                FROM products
                WHERE id = %s
            """, (product_id,)).fetchone()

            if not product:
                raise HTTPException(404, "Product not found")

            price = Decimal(str(product["price"]))
            line_total = price * quantity
            total += line_total
            order_items.append((product_id, quantity, price))

        group = customer["customer_group"]
        discount_rate = {
            "regular": Decimal("0.05"),
            "vip": Decimal("0.10"),
        }.get(group, Decimal("0"))

        discount = (total * discount_rate).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        final_total = total - discount

        order = db.execute("""
            INSERT INTO orders
                (customer_id, status, payment_status,
                 total_amount, discount_amount)
            VALUES (%s, 'pending', 'pending', %s, %s)
            RETURNING *
        """, (request.customer_id, final_total, discount)).fetchone()

        for product_id, quantity, price in order_items:
            db.execute("""
                INSERT INTO order_items
                    (order_id, product_id, quantity, unit_price)
                VALUES (%s, %s, %s, %s)
            """, (order["id"], product_id, quantity, price))

        return dict(order)

    @router.post("/orders/{order_id}/pay")
    def pay_order(order_id: UUID, db=Depends(get_db)):
        order = db.execute("""
            SELECT id, status, payment_status
            FROM orders
            WHERE id = %s
            FOR UPDATE
        """, (order_id,)).fetchone()

        if not order:
            raise HTTPException(404, "Order not found")

        if order["payment_status"] == "paid":
            return {"message": "Order already paid"}

        if order["status"] == "cancelled":
            raise HTTPException(400, "Order is cancelled")

        items = db.execute("""
            SELECT product_id, quantity
            FROM order_items
            WHERE order_id = %s
            ORDER BY product_id
        """, (order_id,)).fetchall()

        if not items:
            raise HTTPException(400, "Order has no items")

        for item in items:
            stock = db.execute("""
                SELECT stock_quantity
                FROM inventory
                WHERE product_id = %s
                FOR UPDATE
            """, (item["product_id"],)).fetchone()

            if not stock or stock["stock_quantity"] < item["quantity"]:
                raise HTTPException(409, "Insufficient stock")

        for item in items:
            db.execute("""
                UPDATE inventory
                SET stock_quantity = stock_quantity - %s,
                    updated_at = NOW()
                WHERE product_id = %s
            """, (item["quantity"], item["product_id"]))

        db.execute("""
            UPDATE orders
            SET payment_status = 'paid',
                status = 'paid',
                updated_at = NOW()
            WHERE id = %s
        """, (order_id,))

        return {
            "message": "Payment successful",
            "order_id": str(order_id),
            "status": "paid"
        }

    @router.get("/orders")
    def get_orders(db=Depends(get_db)):
        rows = db.execute("""
            SELECT * FROM orders ORDER BY created_at DESC
        """).fetchall()
        return [dict(row) for row in rows]

    @router.get("/orders/{order_id}")
    def get_order(order_id: UUID, db=Depends(get_db)):
        order = db.execute("""
            SELECT * FROM orders WHERE id = %s
        """, (order_id,)).fetchone()

        if not order:
            raise HTTPException(404, "Order not found")

        items = db.execute("""
            SELECT * FROM order_items WHERE order_id = %s
        """, (order_id,)).fetchall()

        result = dict(order)
        result["items"] = [dict(item) for item in items]
        return result

    return router

