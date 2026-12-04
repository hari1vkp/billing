from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.customer import Customer, CustomerInteraction
from app.models.invoice import Invoice
from app.models.payment import Payment
from app.repositories.base import BaseRepository


class CustomerRepository(BaseRepository[Customer]):
    model = Customer

    def __init__(self, db: Session):
        super().__init__(db)
        self.db = db

    def search(
        self,
        business_id: str,
        query: str | None,
        skip: int,
        limit: int,
        has_due_balance: bool | None = None,
    ):
        stmt = select(Customer).where(Customer.business_id == business_id)
        if has_due_balance is not None:
            owing = (
                select(func.coalesce(func.sum(Invoice.balance_amount), 0))
                .where(
                    Invoice.business_id == business_id,
                    Invoice.customer_id == Customer.id,
                    Invoice.status.in_(("unpaid", "partially_paid")),
                )
                .correlate(Customer)
                .scalar_subquery()
            )
            stmt = stmt.where(owing > 0 if has_due_balance else owing <= 0)
        if query:
            like = f"%{query}%"
            stmt = stmt.where(
                func.concat(Customer.name, " ", func.coalesce(Customer.phone, ""), " ",
                            func.coalesce(Customer.email, "")).ilike(like)
            )
        total = self.db.execute(
            select(func.count()).select_from(stmt.subquery())
        ).scalar_one()
        items = list(
            self.db.execute(
                stmt.order_by(Customer.created_at.desc()).offset(skip).limit(limit)
            ).scalars().all()
        )
        return items, total

    def lock_for_update(self, business_id: str, customer_id: str) -> Customer | None:
        """Serialize credit-limit checks and FIFO collection against one customer."""
        stmt = select(Customer).where(
            Customer.id == customer_id, Customer.business_id == business_id
        ).with_for_update().execution_options(populate_existing=True)
        return self.db.execute(stmt).scalar_one_or_none()

    def outstanding(self, business_id: str, customer_id: str) -> float:
        value = self.db.execute(
            select(func.coalesce(func.sum(Invoice.balance_amount), 0)).where(
                Invoice.business_id == business_id,
                Invoice.customer_id == customer_id,
                Invoice.status.in_(("unpaid", "partially_paid")),
            )
        ).scalar_one()
        return float(value or 0)

    def outstanding_by_ids(self, business_id: str, customer_ids: list[str]) -> dict[str, float]:
        if not customer_ids:
            return {}
        rows = self.db.execute(
            select(Invoice.customer_id, func.coalesce(func.sum(Invoice.balance_amount), 0))
            .where(
                Invoice.business_id == business_id,
                Invoice.customer_id.in_(customer_ids),
                Invoice.status.in_(("unpaid", "partially_paid")),
            )
            .group_by(Invoice.customer_id)
        ).all()
        return {str(row[0]): float(row[1] or 0) for row in rows}

    def stats(self, business_id: str, customer_id: str) -> dict:
        inv = self.db.execute(
            select(
                func.coalesce(func.sum(Invoice.total_amount - Invoice.credited_amount), 0),
                func.count(Invoice.id),
                func.coalesce(func.sum(Invoice.balance_amount), 0),
                func.max(Invoice.issue_date),
            ).where(
                Invoice.business_id == business_id,
                Invoice.customer_id == customer_id,
                Invoice.status.in_(("paid", "unpaid", "partially_paid")),
            )
        ).one()
        paid = self.db.execute(
            select(
                func.coalesce(func.sum(Payment.amount), 0),
                func.max(Payment.payment_date),
            ).where(
                Payment.business_id == business_id,
                Payment.customer_id == customer_id,
                Payment.status == "confirmed",
            )
        ).one()
        return {
            "total_purchases": float(inv[0] or 0),
            "invoice_count": int(inv[1] or 0),
            "outstanding_balance": float(inv[2] or 0),
            "last_invoice_date": inv[3],
            "total_paid": float(paid[0] or 0),
            "last_transaction_date": paid[1],
        }

    def interactions(self, business_id: str, customer_id: str, limit: int = 50):
        return list(
            self.db.execute(
                select(CustomerInteraction)
                .where(
                    CustomerInteraction.business_id == business_id,
                    CustomerInteraction.customer_id == customer_id,
                )
                .order_by(CustomerInteraction.created_at.desc())
                .limit(limit)
            ).scalars().all()
        )

    def add_interaction(self, interaction: CustomerInteraction) -> CustomerInteraction:
        self.db.add(interaction)
        self.db.flush()
        return interaction
