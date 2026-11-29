import unittest
from decimal import Decimal

from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

import app.models  # noqa: F401
from app.api import shifts, staff_expenses
from app.core.database import Base
from app.models.business import Business
from app.models.cash_shift import CashMovement, CashShift
from app.models.user import User
from app.services.analytics_service import staff_expense_totals


class PayrollTests(unittest.TestCase):
    def test_cash_payout_updates_shift_and_upi_only_updates_expenses(self):
        engine = create_engine("sqlite:///:memory:")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            shop = Business(name="Shop")
            db.add(shop)
            db.flush()
            owner, alice, ben = [
                User(
                    business_id=shop.id, full_name=name, role=role,
                    email=f"{name}@example.com", hashed_password="fixture",
                )
                for name, role in (("Owner", "owner"), ("Alice", "staff"), ("Ben", "staff"))
            ]
            db.add_all([owner, alice, ben])
            db.flush()
            for employee, cycle, amount in ((alice, "daily", 600), (ben, "monthly", 18000)):
                staff_expenses.update_compensation(
                    employee.id, staff_expenses.Compensation(salary_cycle=cycle, salary_amount=amount), owner, db,
                )
            self.assertEqual(len(staff_expenses.expenses_due(owner, db)["items"]), 2)
            daily = staff_expenses.Payout(
                staff_user_id=alice.id, category="salary", pay_cycle="daily",
                amount=600, payment_method="cash_drawer",
            )
            with self.assertRaises(HTTPException):
                staff_expenses.create_expense(daily, owner, db)
            shift = shifts.open_shift(shifts.Count(amount=2000), owner, db)
            result = staff_expenses.create_expense(daily, owner, db)
            self.assertEqual(result["shift_id"], shift["id"])
            movement = db.get(CashMovement, result["cash_movement_id"])
            self.assertEqual((movement.type, movement.amount), ("cash_out", Decimal("600.00")))
            monthly = staff_expenses.Payout(
                staff_user_id=ben.id, category="salary", pay_cycle="monthly",
                amount=18000, payment_method="upi",
            )
            with self.assertRaises(HTTPException):
                staff_expenses.create_expense(monthly, alice, db)
            self.assertIsNone(staff_expenses.create_expense(monthly, owner, db)["shift_id"])
            self.assertEqual(staff_expenses.expenses_due(owner, db)["items"], [])
            self.assertEqual(staff_expense_totals(db, shop.id, "month"), {
                "total_paid": 18600, "cash_paid": 600, "upi_bank_paid": 18000,
            })
            final = shifts.close_shift(shifts.Count(amount=1400), owner, db)
            self.assertEqual(final["expected_cash"], 1400)
            self.assertEqual(final["staff_expenses_cash"], 600)
            self.assertEqual(final["difference"], 0)
            self.assertIsNotNone(db.scalar(select(CashShift.closed_at)))
