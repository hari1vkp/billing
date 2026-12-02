import json
import math
from datetime import datetime
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, JsonValue
from sqlalchemy.orm import Session
from app.core.database import get_db
from app.core.deps import get_current_user
from app.models.user import User
from app.services import workspace_service as store

router = APIRouter(prefix="/workspace-state", tags=["Workspace storage"])
Key = Literal["onboarding", "preferences", "held-bills", "active-cart", "recovery"]


class Change(BaseModel):
    key: Key
    revision: int = Field(ge=0)
    value: JsonValue


class Changes(BaseModel):
    changes: list[Change] = Field(min_length=1, max_length=5)


def validate_value(key, value):
    def numeric(number):
        return isinstance(number, (int, float)) and not isinstance(number, bool) and math.isfinite(number)
    try:
        if len(json.dumps(value, allow_nan=False).encode()) > 8 * 1024 * 1024:
            raise ValueError("Workspace document exceeds 8 MB.")
        if value is None:
            return
        if not isinstance(value, dict):
            raise ValueError("Workspace document must be an object.")
        if key == "onboarding":
            if value.get('region') not in set('IN AU BD CA FR DE IE MY NP NL NZ PH SA SG ZA ES LK AE GB US OTHER'.split()) or value.get('step') not in (1, 2) or isinstance(value.get('step'), bool):
                raise ValueError('Invalid onboarding region or step.')
            if not isinstance(value.get('done'), dict) or any(k not in {'profile', 'payments', 'client', 'invoice'} or not isinstance(v, bool) for k, v in value['done'].items()):
                raise ValueError('Invalid onboarding progress.')
            if any(flag in value and not isinstance(value[flag], bool) for flag in ('finished', 'skipWelcome', 'profileDraft')):
                raise ValueError('Invalid onboarding flags.')
            details = value.get('details')
            if details is not None and (not isinstance(details, dict) or any(not isinstance(details.get(k), str) for k in ('name', 'address', 'industry', 'slug', 'currency', 'timeZone', 'language', 'taxId'))):
                raise ValueError('Invalid onboarding details.')
            if details:
                if any(name in details and not isinstance(details[name], str) for name in ('logo', 'logoDraft')):
                    raise ValueError('Invalid logo draft.')
                gst = details.get('gst')
                if gst is not None and (not isinstance(gst, dict) or not isinstance(gst.get('registered'), bool) or not isinstance(gst.get('gstin'), str) or gst.get('type') not in ('', 'regular', 'composition')):
                    raise ValueError('Invalid GST draft.')
        if key == 'preferences':
            choices = {'billflow.color-theme': {'light', 'dark'}, 'billflow.invoice-template': {'studio', 'ledger', 'minimal', 'thermal'}}
            if any(k not in choices or not isinstance(v, str) or v not in choices[k] for k, v in value.items()):
                raise ValueError('Invalid display preference.')
        if key == "held-bills":
            bills = value.get("bills")
            sequence = value.get("nextWalkIn")
            if not isinstance(sequence, int) or isinstance(sequence, bool) or sequence < 1 or sequence > 2**53 - 1:
                raise ValueError("Invalid held bill sequence.")
            if not isinstance(bills, list) or len(bills) > 1000 or len({b.get('id') for b in bills if isinstance(b, dict)}) != len(bills):
                raise ValueError("Invalid or duplicate held bills.")
            if 'importedIds' in value and (not isinstance(value['importedIds'], list) or not all(isinstance(item, str) for item in value['importedIds'])):
                raise ValueError('Invalid migration identifiers.')
        else:
            bills = [value] if key == "active-cart" else []
        for bill in bills:
            if not isinstance(bill, dict) or bill.get("pricingMode") not in {"retail", "wholesale"} or not isinstance(bill.get("items"), list) or not bill['items']:
                raise ValueError("Invalid saved cart.")
            if key == 'held-bills':
                if not isinstance(bill.get('id'), str) or not bill['id'] or not isinstance(bill.get('label'), str) or not isinstance(bill.get('createdAt'), str):
                    raise ValueError('Invalid held bill identity.')
                datetime.fromisoformat(bill['createdAt'].replace('Z', '+00:00'))
                if not numeric(bill.get('grandTotal')) or bill['grandTotal'] < 0:
                    raise ValueError('Invalid held bill total.')
            if 'note' in bill and not isinstance(bill['note'], str):
                raise ValueError('Invalid cart note.')
            discount = bill.get("invoiceDiscountPct", 0)
            if not numeric(discount) or not 0 <= discount <= 100:
                raise ValueError("Invalid cart discount.")
            for item in bill["items"]:
                quantity, discount = item.get("quantity"), item.get("discount_percent")
                product = item.get('product')
                if not isinstance(product, dict) or not isinstance(product.get('id'), str) or not product['id'] or not isinstance(product.get('name'), str) or not numeric(product.get('price')) or product['price'] < 0:
                    raise ValueError('Invalid saved product snapshot.')
                if not numeric(quantity) or quantity <= 0 or not numeric(discount) or not 0 <= discount <= 100:
                    raise ValueError("Invalid saved cart item.")
    except (ValueError, TypeError, AttributeError, OverflowError) as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("")
def read(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return JSONResponse({key: store.document(store.row_for(db, user.business_id, user.id, key)) for key in store.KEYS}, headers={"Cache-Control": "no-store"})


@router.post("")
def save(data: Changes, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if len({change.key for change in data.changes}) != len(data.changes):
        raise HTTPException(422, "Duplicate workspace document key.")
    store.lock_business(db, user.business_id)
    for change in data.changes:
        validate_value(change.key, change.value)
        if store.document(store.row_for(db, user.business_id, user.id, change.key))["revision"] != change.revision:
            raise HTTPException(409, "Workspace changed in another window. Reload before saving.")
    return {change.key: store.write(db, user.business_id, user.id, change.key, change.value) for change in data.changes}
