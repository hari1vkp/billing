"""Contract tests for the customer-facing display relay.

Covers the two authenticated POS endpoints, the public WebSocket snapshot /
update / heartbeat protocol, the strict customer-data allow-list, and the
tenant + cashier isolation that keeps two POS terminals from colliding.
"""

import time
import unittest
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.websockets import WebSocketDisconnect

import app.models  # noqa: F401 - register every model on the metadata
from app.api import display_ws, pos as pos_api
from app.core.database import Base, get_db
from app.core.deps import get_current_user
from app.models.business import Business
from app.services.display_service import display_hub

CART_DATA = {
    "shop_name": "Display Shop",
    "currency": "INR",
    "items": [
        {"name": "Masala Chai", "quantity": 2, "total": 120.0},
        {"name": "Samosa", "quantity": 1, "total": 21.6},
    ],
    "item_count": 2,
    "discount": 0.0,
    "gst": 21.6,
    "total": 141.6,
    "upi_uri": "upi://pay?pa=shop%40upi&pn=Display+Shop&am=141.60&cu=INR",
    "upi_amount": 141.6,
    "invoice_number": "INV-1001",
    "amount_paid": 0.0,
    "reset_at": 1_700_000_000_000,
}


class CustomerDisplayTests(unittest.TestCase):
    def setUp(self):
        display_hub.reset()
        display_hub.heartbeat_seconds = 30.0

        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)

        db = self.Session()
        business = Business(
            name="Display Shop",
            currency="INR",
            logo_url="https://cdn.example/logo.png",
        )
        other_business = Business(name="Other Shop", currency="INR")
        db.add_all([business, other_business])
        db.commit()
        self.business_id = business.id
        self.other_business_id = other_business.id
        db.close()

        self.current_user = SimpleNamespace(
            business_id=self.business_id, id="cashier-a"
        )
        self.client = TestClient(self._make_app(with_auth=True))

    def tearDown(self):
        self.client.close()
        display_hub.reset()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    # -- helpers -----------------------------------------------------------
    def _make_app(self, with_auth: bool = True) -> FastAPI:
        app = FastAPI()
        app.include_router(pos_api.router, prefix="/api/v1")
        app.include_router(display_ws.router)

        def override_db():
            db = self.Session()
            try:
                yield db
                db.commit()
            except Exception:
                db.rollback()
                raise
            finally:
                db.close()

        app.dependency_overrides[get_db] = override_db
        if with_auth:
            app.dependency_overrides[get_current_user] = lambda: self.current_user
        return app

    def _session(self) -> dict:
        response = self.client.post("/api/v1/pos/display/session")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def _push(self, code: str, state: str = "cart", data: dict | None = None):
        return self.client.post(
            "/api/v1/pos/display/push",
            json={
                "display_code": code,
                "state": state,
                "data": CART_DATA if data is None else data,
            },
        )

    # -- auth / session ----------------------------------------------------
    def test_session_requires_authentication(self):
        client = TestClient(self._make_app(with_auth=False))
        try:
            response = client.post("/api/v1/pos/display/session")
            self.assertEqual(response.status_code, 401)
            push = client.post(
                "/api/v1/pos/display/push",
                json={"display_code": "ABCD2345", "state": "cart", "data": CART_DATA},
            )
            self.assertEqual(push.status_code, 401)
        finally:
            client.close()

    def test_session_contract_and_reuse(self):
        first = self._session()
        self.assertEqual(
            set(first), {"display_code", "url", "connected_clients"}
        )
        self.assertEqual(first["connected_clients"], 0)
        self.assertRegex(first["display_code"], r"^[A-HJ-NP-Z2-9]{8}$")
        self.assertEqual(first["url"], "/customer-display?code=" + first["display_code"])

        second = self._session()
        self.assertEqual(second["display_code"], first["display_code"])

    def test_terminal_parameter_separates_rooms(self):
        front = self.client.post(
            "/api/v1/pos/display/session?terminal=front"
        ).json()
        back = self.client.post(
            "/api/v1/pos/display/session?terminal=back"
        ).json()
        front_again = self.client.post(
            "/api/v1/pos/display/session?terminal=front"
        ).json()
        self.assertNotEqual(front["display_code"], back["display_code"])
        self.assertEqual(front["display_code"], front_again["display_code"])

    def test_session_pairing_qr_uses_validated_origin(self):
        response = self.client.post(
            "/api/v1/pos/display/session",
            params={"origin": "https://pos.example"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body["pairing_matrix"])
        self.assertTrue(
            all(set(row) <= {"0", "1"} for row in body["pairing_matrix"])
        )

        bad = self.client.post(
            "/api/v1/pos/display/session",
            params={"origin": "https://pos.example/evil"},
        )
        self.assertEqual(bad.status_code, 400)

    # -- relay -------------------------------------------------------------
    def test_snapshot_update_and_connected_count(self):
        code = self._session()["display_code"]
        with self.client.websocket_connect(f"/ws/display/{code.lower()}") as ws:
            snapshot = ws.receive_json()
            self.assertEqual(snapshot["type"], "snapshot")
            self.assertEqual(snapshot["state"], "idle")
            self.assertEqual(snapshot["connected_clients"], 1)
            self.assertEqual(snapshot["data"]["shop_name"], "Display Shop")
            self.assertEqual(snapshot["data"]["currency"], "INR")

            response = self._push(code, "cart")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json(), {"connected_clients": 1})

            update = ws.receive_json()
            self.assertEqual(update["type"], "update")
            self.assertEqual(update["state"], "cart")
            self.assertEqual(update["data"]["total"], 141.6)
            self.assertEqual(update["data"]["items"][0]["name"], "Masala Chai")
            self.assertEqual(update["data"]["reset_at"], 1_700_000_000_000)

    def test_late_display_receives_latest_snapshot(self):
        code = self._session()["display_code"]
        self.assertEqual(self._push(code, "cart").status_code, 200)
        with self.client.websocket_connect(f"/ws/display/{code}") as ws:
            snapshot = ws.receive_json()
            self.assertEqual(snapshot["type"], "snapshot")
            self.assertEqual(snapshot["state"], "cart")
            self.assertEqual(snapshot["data"]["invoice_number"], "INV-1001")

    def test_heartbeat_and_client_ping(self):
        display_hub.heartbeat_seconds = 0.05
        code = self._session()["display_code"]
        with self.client.websocket_connect(f"/ws/display/{code}") as ws:
            self.assertEqual(ws.receive_json()["type"], "snapshot")
            heartbeat = ws.receive_json()
            self.assertEqual(heartbeat["type"], "heartbeat")
            self.assertIsInstance(heartbeat["ts"], int)

            ws.send_text("ping")
            pong = ws.receive_json()
            self.assertEqual(pong["type"], "heartbeat")

    # -- strict payload allow-list ----------------------------------------
    def test_unknown_data_field_is_rejected(self):
        code = self._session()["display_code"]
        data = dict(CART_DATA, customer_phone="+919999999999")
        response = self._push(code, "cart", data)
        self.assertEqual(response.status_code, 422)
        self.assertIn("customer_phone", response.text)

    def test_invalid_state_and_upi_uri_are_rejected(self):
        code = self._session()["display_code"]
        self.assertEqual(self._push(code, "CART!").status_code, 422)
        bad_upi = dict(CART_DATA, upi_uri="javascript:alert(1)")
        self.assertEqual(self._push(code, "cart", bad_upi).status_code, 422)
        bad_logo = dict(CART_DATA, logo_url="javascript:alert(1)")
        self.assertEqual(self._push(code, "cart", bad_logo).status_code, 422)

    def test_payment_qr_snapshot_is_safe(self):
        code = self._session()["display_code"]
        data = dict(CART_DATA, qr_svg="<svg><script>alert(1)</script></svg>")
        self.assertEqual(self._push(code, "payment_qr", data).status_code, 422)
        bad_matrix = dict(CART_DATA, qr_matrix=["01", "abc"])
        self.assertEqual(self._push(code, "payment_qr", bad_matrix).status_code, 422)

        data = dict(CART_DATA, qr_matrix=["01", "10"])
        self.assertEqual(self._push(code, "payment_qr", data).status_code, 200)
        with self.client.websocket_connect(f"/ws/display/{code}") as ws:
            snapshot = ws.receive_json()
            self.assertEqual(snapshot["state"], "payment_qr")
            self.assertEqual(snapshot["data"]["upi_uri"], data["upi_uri"])
            self.assertEqual(snapshot["data"]["qr_matrix"], data["qr_matrix"])

    # -- tenant / cashier isolation ---------------------------------------
    def test_push_is_scoped_to_tenant_and_cashier(self):
        code_a = self._session()["display_code"]

        # A second cashier in the same tenant gets a different room.
        self.current_user = SimpleNamespace(
            business_id=self.business_id, id="cashier-b"
        )
        code_b = self._session()["display_code"]
        self.assertNotEqual(code_b, code_a)

        # Cashier B cannot drive cashier A's display.
        self.assertEqual(self._push(code_a).status_code, 404)
        self.assertEqual(self._push(code_b).status_code, 200)

        # Nor can a user from another tenant, even with the right code.
        self.current_user = SimpleNamespace(
            business_id=self.other_business_id, id="cashier-c"
        )
        self.assertEqual(self._push(code_a).status_code, 404)
        self.assertEqual(self._push("ZZZZ2345").status_code, 404)

    def test_status_endpoint_reports_connections(self):
        code = self._session()["display_code"]
        empty = self.client.get(
            "/api/v1/pos/display/status", params={"code": code}
        )
        self.assertEqual(empty.status_code, 200, empty.text)
        self.assertEqual(empty.json(), {"connected_clients": 0})

        with self.client.websocket_connect(f"/ws/display/{code}") as ws:
            self.assertEqual(ws.receive_json()["type"], "snapshot")
            live = self.client.get(
                "/api/v1/pos/display/status", params={"code": code}
            )
            self.assertEqual(live.json(), {"connected_clients": 1})

        self.current_user = SimpleNamespace(
            business_id=self.other_business_id, id="cashier-c"
        )
        denied = self.client.get(
            "/api/v1/pos/display/status", params={"code": code}
        )
        self.assertEqual(denied.status_code, 404)

    def test_unknown_display_code_closes_socket(self):
        with self.assertRaises(WebSocketDisconnect) as ctx:
            with self.client.websocket_connect("/ws/display/ZZZZ2345") as ws:
                ws.receive_json()
        self.assertEqual(ctx.exception.code, 4404)

    def test_disconnect_lowers_connected_count(self):
        code = self._session()["display_code"]
        with self.client.websocket_connect(f"/ws/display/{code}") as ws:
            self.assertEqual(ws.receive_json()["connected_clients"], 1)
            self.assertEqual(
                self._push(code, "cart").json()["connected_clients"], 1
            )

        deadline = time.monotonic() + 2
        count = None
        while time.monotonic() < deadline:
            count = self._push(code, "idle").json()["connected_clients"]
            if count == 0:
                break
            time.sleep(0.02)
        self.assertEqual(count, 0)

    def test_public_socket_connect_works_without_auth(self):
        code = self._session()["display_code"]
        unauthenticated = TestClient(self._make_app(with_auth=False))
        try:
            with unauthenticated.websocket_connect(f"/ws/display/{code}") as ws:
                self.assertEqual(ws.receive_json()["type"], "snapshot")
        finally:
            unauthenticated.close()


if __name__ == "__main__":
    unittest.main()
