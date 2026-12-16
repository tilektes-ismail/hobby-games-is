
from decimal import Decimal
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

    @router.post("/orders")
    def create_order(
        request: CreateOrderInput,
        db=Depends(get_db),
    ):
        quantities = {}

        for item in request.items:
            key = item.product_id
            quantities[key] = quantities.get(key, 0) + item.quantity

        total = Decimal("0.00")
        order_items = []

        for product_id, quantity in quantities.items():
            product = db.execute(
                """
                SELECT id, price
                FROM products
                WHERE id = %s
                """,
                (product_id,),
            ).fetchone()

            if not product:
                raise HTTPException(404, "Product not found")

            price = Decimal(str(product["price"]))
            line_total = price * quantity
            total += line_total

            order_items.append(
                (product_id, quantity, price, line_total)
            )

        order = db.execute(
            """
            INSERT INTO orders (customer_id, total_amount)
            VALUES (%s, %s)
            RETURNING id, customer_id, status,
                      payment_status, total_amount, created_at
            """,
            (request.customer_id, total),
        ).fetchone()

        for product_id, quantity, price, line_total in order_items:
            db.execute(
                """
                INSERT INTO order_items
                    (order_id, product_id, quantity,
                     unit_price, line_total)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (
                    order["id"],
                    product_id,
                    quantity,
                    price,
                    line_total,
                ),
            )

        return dict(order)

    @router.post("/orders/{order_id}/pay")
    def pay_order(order_id: UUID, db=Depends(get_db)):
        order = db.execute(
            """
            SELECT id, status, payment_status
            FROM orders
            WHERE id = %s
            FOR UPDATE
            """,
            (order_id,),
        ).fetchone()

        if not order:
            raise HTTPException(404, "Order not found")

        if order["payment_status"] == "paid":
            return {
                "message": "Order already paid",
                "order_id": str(order_id),
            }

        if order["status"] == "cancelled":
            raise HTTPException(400, "Order is cancelled")

        items = db.execute(
            """
            SELECT product_id, quantity
            FROM order_items
            WHERE order_id = %s
            ORDER BY product_id
            """,
            (order_id,),
        ).fetchall()

        if not items:
            raise HTTPException(400, "Order has no items")

        for item in items:
            stock = db.execute(
                """
                SELECT stock_quantity
                FROM inventory
                WHERE product_id = %s
                FOR UPDATE
                """,
                (item["product_id"],),
            ).fetchone()

            if not stock:
                raise HTTPException(404, "Inventory record not found")

            if stock["stock_quantity"] < item["quantity"]:
                raise HTTPException(
                    409,
                    "Not enough stock for product "
                    + str(item["product_id"]),
                )

        for item in items:
            db.execute(
                """
                UPDATE inventory
                SET stock_quantity = stock_quantity - %s
                WHERE product_id = %s
                """,
                (item["quantity"], item["product_id"]),
            )

        db.execute(
            """
            UPDATE orders
            SET payment_status = 'paid',
                status = 'paid',
                paid_at = NOW()
            WHERE id = %s
            """,
            (order_id,),
        )

        return {
            "message": "Payment successful",
            "order_id": str(order_id),
            "status": "paid",
        }

    @router.get("/orders")
    def get_orders(db=Depends(get_db)):
        rows = db.execute(
            """
            SELECT id, customer_id, status, payment_status,
                   total_amount, created_at
            FROM orders
            ORDER BY created_at DESC
            """
        ).fetchall()

        return [dict(row) for row in rows]

    @router.get("/orders/{order_id}")
    def get_order(order_id: UUID, db=Depends(get_db)):
        order = db.execute(
            """
            SELECT id, customer_id, status, payment_status,
                   total_amount, created_at, paid_at
            FROM orders
            WHERE id = %s
            """,
            (order_id,),
        ).fetchone()

        if not order:
            raise HTTPException(404, "Order not found")

        items = db.execute(
            """
            SELECT product_id, quantity, unit_price, line_total
            FROM order_items
            WHERE order_id = %s
            """,
            (order_id,),
        ).fetchall()

        result = dict(order)
        result["items"] = [dict(item) for item in items]

        return result

    return router
