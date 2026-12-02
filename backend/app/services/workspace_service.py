"""Versioned workspace documents; financial checkout still validates catalogue data."""
import json
from sqlalchemy import select
from app.models.business import Business
from app.models.workspace_state import WorkspaceState

KEYS = ("onboarding", "preferences", "held-bills", "active-cart", "recovery")


def row_for(db, business_id, user_id, key):
    return db.scalar(select(WorkspaceState).where(
        WorkspaceState.business_id == business_id,
        WorkspaceState.scope == ("shared" if key == "held-bills" else user_id),
        WorkspaceState.key == key,
    ))


def document(row):
    return {"revision": row.revision, "value": json.loads(row.payload)} if row else {"revision": 0, "value": None}


def lock_business(db, business_id):
    db.scalar(select(Business).where(Business.id == business_id).with_for_update(key_share=True))


def write(db, business_id, user_id, key, value):
    row = row_for(db, business_id, user_id, key)
    if row is None:
        row = WorkspaceState(business_id=business_id, scope="shared" if key == "held-bills" else user_id, key=key, revision=0)
        db.add(row)
    row.revision += 1
    row.payload = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    db.flush()
    return document(row)


def clear_checkout_cart(db, business_id, user_id):
    if user_id and row_for(db, business_id, user_id, "active-cart"):
        write(db, business_id, user_id, "active-cart", None)
