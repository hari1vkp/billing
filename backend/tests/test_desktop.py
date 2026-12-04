"""Exercise the real isolated local API process, including restart and restore."""
from contextlib import closing
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from uuid import uuid4

import httpx


class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="billflow-desktop-test-")
        self.addCleanup(self.directory.cleanup)
        self.start()
        self.addCleanup(self.stop)

    def start(self):
        executable = os.environ.get("BILLFLOW_TEST_API")
        command = [executable] if executable else [sys.executable, str(Path(__file__).resolve().parents[1] / "desktop_entry.py")]
        self.log = tempfile.TemporaryFile(mode="w+")
        self.process = subprocess.Popen(command + ["--data-dir", self.directory.name], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log, text=True)
        line = self.process.stdout.readline()
        if not line:
            self.log.seek(0)
            self.fail(self.log.read())
        connection = json.loads(line)
        self.client = httpx.Client(base_url=connection["url"] + "/", headers={"X-BillFlow-Desktop": connection["token"]}, trust_env=False, timeout=20)

    def stop(self, expected=0):
        self.client.close()
        self.process.stdin.close()
        self.process.wait(timeout=15)
        self.assertEqual(self.process.returncode, expected)
        self.process.stdout.close()
        self.log.close()

    def request(self, method, path, **kwargs):
        response = self.client.request(method, path, **kwargs)
        self.assertLess(response.status_code, 300, response.text)
        return response

    def register(self):
        response = self.request("POST", "auth/register", json={"business_name": "Offline shop", "owner_name": "Owner", "email": "owner@example.com", "password": "Offline@1234"}).json()
        response = self.request("POST", "auth/refresh", json={"refresh_token": response["refresh_token"]}).json()
        self.client.headers["Authorization"] = "Bearer " + response["access_token"]
        return response

    def test_returns_backup_and_offline_recovery_release_flow(self):
        session=self.register()
        self.request('POST','business/users',json={'full_name':'Cashier','email':'cashier@example.com','password':'Cashier@1234','role':'staff'})
        staff=self.request('POST','auth/login',json={'email':'cashier@example.com','password':'Cashier@1234'}).json()
        staff_headers={'Authorization':'Bearer '+staff['access_token']}
        staff_id=staff['user']['id']
        self.assertEqual(self.client.post('auth/staff/'+staff_id+'/reset-password',json={'current_password':'wrong','new_password':'NewCashier@1234'}).status_code,403)
        self.request('POST','auth/staff/'+staff_id+'/reset-password',json={'current_password':'Offline@1234','new_password':'NewCashier@1234'})
        self.assertEqual(self.client.get('auth/me',headers=staff_headers).status_code,401)
        self.assertEqual(self.client.post('auth/login',json={'email':'cashier@example.com','password':'Cashier@1234'}).status_code,401)
        active_staff=self.request('POST','auth/login',json={'email':'cashier@example.com','password':'NewCashier@1234'}).json()
        staff_headers={'Authorization':'Bearer '+active_staff['access_token']}

        self.assertEqual(self.client.get('desktop/automatic-backup',headers=staff_headers).status_code,403)
        self.assertEqual(self.client.post('auth/recovery-key',json={'current_password':'Cashier@1234'},headers=staff_headers).status_code,403)
        self.assertEqual(self.client.get('invoices/no-such-id/credit-notes',headers=staff_headers).status_code,403)
        product=self.request('POST','products',json={'name':'Release return item','price':100,'stock':5}).json()
        sale=self.request('POST','pos/checkout',json={'items':[{'product_id':product['id'],'quantity':2}],'method':'cash','checkout_key':str(uuid4())}).json()['invoice']
        self.request('POST','shifts/open',json={'amount':200})
        payload={'request_key':str(uuid4()),'reason':'Customer return','items':[{'invoice_item_id':sale['items'][0]['id'],'quantity':1,'restock':True}]}
        note=self.request('POST','invoices/'+sale['id']+'/returns',json=payload).json()
        self.assertEqual(self.request('POST','invoices/'+sale['id']+'/returns',json=payload).json()['id'],note['id'])
        refund={'request_key':str(uuid4()),'amount':40,'method':'cash'}
        self.request('POST','credit-notes/'+note['id']+'/settle',json=refund)
        self.assertEqual(self.request('GET','products/'+product['id']).json()['stock'],4)
        self.assertTrue(self.request('GET','credit-notes/'+note['id']+'/pdf').content.startswith(b'%PDF'))
        self.assertEqual(self.request('GET','shifts/current').json()['cash_out'],40)
        replacement=self.request('POST','products',json={'name':'Replacement item','price':80,'stock':3}).json()
        exchange={'request_key':str(uuid4()),'amount':60,'method':'exchange','replacement_expected_total':80,'replacement':{'items':[{'product_id':replacement['id'],'quantity':1}]},'replacement_payments':[{'method':'cash','amount':20}]}
        self.assertEqual(self.client.post('credit-notes/'+note['id']+'/settle',json={**exchange,'replacement_expected_total':1}).status_code,400)
        self.assertEqual(self.request('GET','products/'+replacement['id']).json()['stock'],3)
        completed=self.request('POST','credit-notes/'+note['id']+'/settle',json=exchange).json()
        replacement_invoice=self.request('GET','invoices/'+completed['replacement_invoice_id']).json()
        self.assertEqual(replacement_invoice['balance_amount'],0)
        for payment in self.request('GET','invoices/'+sale['id']+'/payments').json():
            self.assertEqual(self.client.post('payments/'+payment['id']+'/fail').status_code,400)
        transfer=next(p for p in self.request('GET','invoices/'+completed['replacement_invoice_id']+'/payments').json() if p['method']=='other')
        self.assertEqual(self.client.post('payments/'+transfer['id']+'/refund').status_code,400)

        self.assertEqual(self.request('GET','products/'+replacement['id']).json()['stock'],2)
        self.assertEqual(self.request('GET','shifts/current').json()['cash_sales'],20)
        self.assertEqual(self.request('POST','credit-notes/'+note['id']+'/settle',json=exchange).json(),completed)

        self.assertEqual(self.client.patch('invoices/'+sale['id']+'/status',json={'status':'cancelled'}).status_code,400)
        destination=str(Path(self.directory.name)/'scheduled-backups')
        self.request('PATCH','desktop/automatic-backup',json={'enabled':True,'directory':destination,'interval_hours':24,'retain':2})
        result=self.request('POST','desktop/automatic-backup/run').json()
        self.assertIsNone(result['last_error']);self.assertTrue(Path(result['last_file']).exists())
        raw=self.request('POST','auth/recovery-key',json={'current_password':'Offline@1234'}).json()['recovery_key']
        backup=self.request('GET','desktop/backup').content
        malformed=Path(self.directory.name)/'inconsistent-credit.sqlite3';malformed.write_bytes(backup)
        with closing(sqlite3.connect(malformed)) as invalid,invalid:
            invalid.execute('UPDATE credit_note_items SET amount=amount+1')
        self.assertEqual(self.client.post('desktop/restore',files={'file':('bad-credit.sqlite3',malformed.read_bytes())}).status_code,400)
        self.assertEqual(self.request('GET','invoices/'+sale['id']).json()['credited_amount'],100)
        self.request('POST','auth/recover-offline',json={'email':'owner@example.com','recovery_key':raw,'new_password':'Recovered@1234'})
        self.assertEqual(self.client.get('auth/me').status_code,401)
        new=self.request('POST','auth/login',json={'email':'owner@example.com','password':'Recovered@1234'}).json()
        self.client.headers['Authorization']='Bearer '+new['access_token']
        self.assertEqual(self.client.post('auth/recover-offline',json={'email':'owner@example.com','recovery_key':raw,'new_password':'Another@1234'}).status_code,400)
        self.stop();self.start()
        new=self.request('POST','auth/login',json={'email':'owner@example.com','password':'Recovered@1234'}).json()
        self.client.headers['Authorization']='Bearer '+new['access_token']
        self.assertEqual(len(self.request('GET','invoices/'+sale['id']+'/credit-notes').json()),1)
        self.request('POST','desktop/restore',files={'file':('critical.sqlite3',backup)})
        new=self.request('POST','auth/login',json={'email':'owner@example.com','password':'Offline@1234'}).json()
        self.client.headers['Authorization']='Bearer '+new['access_token']
        self.assertEqual(self.request('GET','auth/recovery-key').json()['configured'],False)
        self.assertEqual(self.request('GET','invoices/'+sale['id']).json()['credited_amount'],100)
        def competing_return(_):
            competing={**payload,'request_key':str(uuid4())}
            return self.client.post('invoices/'+sale['id']+'/returns',json=competing).status_code
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            self.assertEqual(sorted(executor.map(competing_return,range(2))),[200,409])
        self.assertEqual(self.request('GET','products/'+product['id']).json()['stock'],5)


    def test_restore_v1_backup_adds_security_and_credit_schema_without_repricing(self):
        self.register()
        product=self.request('POST','products',json={'name':'Historical item','price':99.95,'stock':5}).json()
        sale=self.request('POST','pos/checkout',json={'items':[{'product_id':product['id'],'quantity':1}],'method':'cash','checkout_key':str(uuid4())}).json()['invoice']
        previous=Path(self.directory.name)/'previous-v1.sqlite3'
        previous.write_bytes(self.request('GET','desktop/backup').content)
        with closing(sqlite3.connect(previous)) as db,db:
            for table in ('credit_settlements','credit_note_items','credit_notes','account_security','desktop_settings'):
                db.execute('DROP TABLE '+table)
            db.execute('ALTER TABLE invoices DROP COLUMN credited_amount')
            db.execute('PRAGMA user_version=1')
        self.request('POST','desktop/restore',files={'file':('previous.sqlite3',previous.read_bytes())})
        session=self.request('POST','auth/login',json={'email':'owner@example.com','password':'Offline@1234'}).json()
        self.client.headers['Authorization']='Bearer '+session['access_token']
        restored=self.request('GET','invoices/'+sale['id']).json()
        self.assertEqual(restored['total_amount'],99.95);self.assertEqual(restored['paid_amount'],99.95);self.assertEqual(restored['credited_amount'],0)
        self.assertEqual(self.request('GET','products/'+product['id']).json()['stock'],4)
        self.assertEqual(self.request('GET','invoices/'+sale['id']+'/credit-notes').json(),[])

    def test_refresh_reuse_revokes_the_rotated_session(self):
        session = self.register()
        rotated = self.request("POST", "auth/refresh", json={"refresh_token": session["refresh_token"]}).json()
        self.assertEqual(self.client.post("auth/refresh", json={"refresh_token": session["refresh_token"]}).status_code, 401)
        self.assertEqual(self.client.post("auth/refresh", json={"refresh_token": rotated["refresh_token"]}).status_code, 401)

    def test_workspace_checkout_restart_and_older_backup_restore(self):
        self.register()
        docs = self.request('GET', 'workspace-state')
        self.assertEqual(docs.headers['cache-control'], 'no-store')
        self.assertEqual(self.client.get('workspace-state', headers={'Authorization': ''}).status_code, 401)
        product = self.request('POST', 'products', json={'name': 'Recovery item', 'price': 5, 'stock': 10}).json()
        cart = {'items': [{'product': product, 'quantity': 1, 'discount_percent': 0}], 'pricingMode': 'retail', 'invoiceDiscountPct': 0, 'note': 'Keep this draft'}
        invalid_cart = {**cart, 'items': [{'product': {'id': product['id']}, 'quantity': 1, 'discount_percent': 0}]}
        for key, invalid_value in (('active-cart', invalid_cart), ('held-bills', {'bills': [], 'nextWalkIn': 1, 'importedIds': {}})):
            self.assertEqual(self.client.post('workspace-state', json={'changes': [{'key': key, 'revision': 0, 'value': invalid_value}]}).status_code, 422)
        self.request('POST', 'workspace-state', json={'changes': [{'key': 'active-cart', 'revision': 0, 'value': cart}, {'key': 'onboarding', 'revision': 0, 'value': {'region': 'IN', 'step': 1, 'done': {}, 'finished': True, 'details': {'name': 'Shop', 'industry': 'Retail', 'address': '', 'slug': 'shop', 'currency': 'INR', 'timeZone': 'Asia/Kolkata', 'language': 'en', 'taxId': ''}}}]})
        checkout = {'items': [{'product_id': product['id'], 'quantity': 1}], 'method': 'cash', 'checkout_key': str(uuid4()), 'cart_revision': 1}
        self.assertEqual(self.client.post('pos/checkout', json={**checkout, 'cart_revision': 0}).status_code, 400)
        self.assertEqual(self.request('GET', 'products/' + product['id']).json()['stock'], 10)
        self.assertEqual(self.request('GET', 'workspace-state').json()['active-cart']['value'], cart)
        invoice = self.request('POST', 'pos/checkout', json=checkout).json()['invoice']
        saved = self.request('GET', 'workspace-state').json()
        self.assertEqual(saved['active-cart'], {'revision': 2, 'value': None})
        self.assertEqual(self.client.post('workspace-state', json={'changes': [{'key': 'active-cart', 'revision': 1, 'value': cart}]}).status_code, 409)
        self.request('POST', 'workspace-state', json={'changes': [{'key': 'active-cart', 'revision': 2, 'value': cart}]})
        self.assertEqual(self.request('POST', 'pos/checkout', json=checkout).json()['invoice']['id'], invoice['id'])
        self.assertEqual(self.request('GET', 'workspace-state').json()['active-cart']['value'], cart)
        backup = self.request('GET', 'desktop/backup').content
        self.stop(); self.start()
        session = self.request('POST', 'auth/login', json={'email': 'owner@example.com', 'password': 'Offline@1234'}).json()
        self.client.headers['Authorization'] = 'Bearer ' + session['access_token']
        self.assertEqual(self.request('GET', 'workspace-state').json()['active-cart']['value'], cart)
        restored = self.request('POST', 'desktop/restore', files={'file': ('workspace.sqlite3', backup)}).json()
        session = self.request('POST', 'auth/login', json={'email': 'owner@example.com', 'password': 'Offline@1234'}).json()
        self.client.headers['Authorization'] = 'Bearer ' + session['access_token']
        self.assertEqual(self.request('GET', 'workspace-state').json()['onboarding']['value']['details']['industry'], 'Retail')
        old = Path(self.directory.name) / 'old-backup.sqlite3'
        invalid = Path(self.directory.name) / 'invalid-workspace.sqlite3'
        invalid.write_bytes(backup)
        with closing(sqlite3.connect(invalid)) as db, db:
            db.execute("UPDATE workspace_state SET payload='not-json'")
        self.assertEqual(self.client.post('desktop/restore', files={'file': ('invalid.sqlite3', invalid.read_bytes())}).status_code, 400)
        self.assertEqual(self.request('GET', 'workspace-state').json()['active-cart']['value'], cart)
        old.write_bytes(backup)
        with closing(sqlite3.connect(old)) as db, db:
            db.execute('DROP TABLE workspace_state')
            db.execute('PRAGMA user_version=1')
        self.request('POST', 'desktop/restore', files={'file': ('older.sqlite3', old.read_bytes())})
        session = self.request('POST', 'auth/login', json={'email': 'owner@example.com', 'password': 'Offline@1234'}).json()
        self.client.headers['Authorization'] = 'Bearer ' + session['access_token']
        self.assertEqual(self.request('GET', 'workspace-state').json()['active-cart'], {'revision': 0, 'value': None})

    def test_invoice_designs_logo_and_private_preview_persist_offline(self):
        from tests.test_invoice_documents import sample_document
        _, business, _, _ = sample_document()
        self.register()
        logo = self.request("PATCH", "business", json={"logo_url": business.logo_url}).json()["logo_url"]
        self.assertTrue(logo.startswith("data:image/png;base64,"))
        product = self.request("POST", "products", json={"name": "Receipt item", "sku": "RECEIPT-01", "price": 100, "stock": 10}).json()
        sale = self.request("POST", "pos/checkout", json={"items": [{"product_id": product["id"], "quantity": 2, "discount_percent": 10}], "method": "cash", "checkout_key": str(uuid4())}).json()
        path = "invoices/" + sale["invoice"]["id"]
        for template in ("studio", "ledger", "minimal", "thermal"):
            preview = self.request("GET", path + "/preview", params={"template": template})
            self.assertIn('alt="Business logo"', preview.text)
            self.assertIn("180.00", preview.text)
            if template != "thermal":
                self.assertIn("SKU RECEIPT-01", preview.text)
            self.assertNotIn(sale["invoice"]["transaction_ref"], preview.text)
            self.assertEqual(preview.headers["cache-control"], "no-store")
            pdf = self.request("GET", path + "/pdf", params={"template": template})
            self.assertTrue(pdf.content.startswith(b"%PDF"))
        self.assertEqual(self.client.get(path + "/pdf?template=unknown").status_code, 422)
        self.assertEqual(self.client.get(path + "/preview", headers={"Authorization": ""}).status_code, 401)
        self.assertEqual(self.client.get("invoices/missing/preview").status_code, 404)
        self.assertEqual(self.client.patch("business", json={"logo_url": "file:///etc/passwd"}).status_code, 422)
        self.stop()
        self.start()
        tokens = self.request("POST", "auth/login", json={"email": "owner@example.com", "password": "Offline@1234"}).json()
        self.client.headers["Authorization"] = "Bearer " + tokens["access_token"]
        self.assertEqual(self.request("GET", "business").json()["logo_url"], logo)
        self.assertIn('alt="Business logo"', self.request("GET", path + "/preview").text)
        self.request("PATCH", "business", json={"logo_url": None})
        self.assertIn('aria-label="Business mark"', self.request("GET", path + "/preview").text)

    def test_overselling_keeps_negative_stock_and_full_movement(self):
        self.register()
        product = self.request("POST", "products", json={"name": "Oversold Item", "price": 5, "stock": 1}).json()
        self.request("POST", "pos/checkout", json={"items": [{"product_id": product["id"], "quantity": 3}], "method": "cash", "checkout_key": str(uuid4())})
        self.assertEqual(self.request("GET", "products/" + product["id"]).json()["stock"], -2)
        movements = self.request("GET", "inventory/movements", params={"product_id": product["id"], "reason": "sale"}).json()["items"]
        self.assertEqual(len(movements), 1)
        movement = movements[0]
        self.assertEqual((movement["quantity_before"], movement["quantity_change"], movement["quantity_after"]), (1, -3, -2))
        self.request("PATCH", "products/" + product["id"], json={"name": "Renamed Oversold Item", "stock": -2})
        self.request("POST", "inventory/adjust", json={"product_id": product["id"], "quantity_change": 1, "reason": "correction"})
        self.assertEqual(self.request("GET", "products/" + product["id"]).json()["stock"], -1)

    def test_persistent_sale_backup_restore_and_private_transport(self):
        self.assertEqual(self.client.get("auth/google/config", headers={"X-BillFlow-Desktop": "wrong"}).status_code, 403)
        self.assertEqual(self.client.get("public/invoices/example").status_code, 404)
        self.register()
        from tests.test_invoice_documents import sample_document
        logo = self.request("PATCH", "business", json={"logo_url": sample_document()[1].logo_url}).json()["logo_url"]
        product = self.request("POST", "products", json={"name": "Fractional item <img src='https://example.invalid/private.png'/>", "price": 0.10, "stock": 10, "gst_rate": 18}).json()
        payload = {"items": [{"product_id": product["id"], "quantity": 0.35}], "method": "cash", "checkout_key": str(uuid4()), "expected_total": "0.04"}
        sale = self.request("POST", "pos/checkout", json=payload).json()
        self.assertEqual(sale["invoice"]["total_amount"], 0.04)
        repeat = self.request("POST", "pos/checkout", json=payload).json()
        self.assertEqual(sale["invoice"]["id"], repeat["invoice"]["id"])
        pdf = self.request("GET", "invoices/" + sale["invoice"]["id"] + "/pdf")
        self.assertTrue(pdf.content.startswith(b"%PDF-"))
        self.request("GET", "analytics/overview")
        self.request("POST", "desktop/preferences", json={"values": {"billflow.color-theme": "dark", "bf_access_token": "must-not-be-backed-up"}})
        backup = self.request("GET", "desktop/backup").content
        self.assertTrue(backup.startswith(b"SQLite format 3"))
        self.request("POST", "products", json={"name": "After backup", "price": 12})
        invalid = self.client.post("desktop/restore", files={"file": ("bad.db", b"not a database")})
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(self.request("GET", "products").json()["total"], 2)
        corrupted = Path(self.directory.name) / "invalid-backup.sqlite3"
        for statement in ("PRAGMA user_version=999", "UPDATE invoices SET total_amount='invalid'"):
            corrupted.write_bytes(backup)
            with closing(sqlite3.connect(corrupted)) as connection, connection:
                connection.execute(statement)
            rejected = self.client.post("desktop/restore", files={"file": ("invalid.sqlite3", corrupted.read_bytes())})
            self.assertEqual(rejected.status_code, 400)
            self.assertEqual(self.request("GET", "products").json()["total"], 2)
        restored = self.request("POST", "desktop/restore", files={"file": ("backup.sqlite3", backup)}).json()
        self.assertEqual(restored["preferences"], {"billflow.color-theme": "dark"})
        self.assertEqual(self.client.get("auth/me").status_code, 401)
        self.stop()
        self.start()
        tokens = self.request("POST", "auth/login", json={"email": "owner@example.com", "password": "Offline@1234"}).json()
        self.client.headers["Authorization"] = "Bearer " + tokens["access_token"]
        self.assertEqual(self.request("GET", "products").json()["total"], 1)
        self.assertEqual(self.request("GET", "invoices").json()["total"], 1)
        self.assertEqual(self.request("GET", "business").json()["logo_url"], logo)
        db = Path(self.directory.name) / "desktop.sqlite3"
        with closing(sqlite3.connect(db)) as connection, connection:
            self.assertEqual(connection.execute("PRAGMA quick_check").fetchone()[0], "ok")
            self.assertEqual(connection.execute("SELECT total_amount, typeof(total_amount) FROM invoices").fetchone(), (4, "integer"))
            self.assertEqual(connection.execute("SELECT stock FROM products").fetchone()[0], 9650)
        self.assertTrue(list((Path(self.directory.name) / "backups").glob("*.sqlite3")))

    def test_concurrent_checkouts_allocate_unique_numbers(self):
        self.register()
        product = self.request("POST", "products", json={"name": "Item", "price": 1, "stock": 20}).json()
        def checkout(_):
            return self.request("POST", "pos/checkout", json={"items": [{"product_id": product["id"], "quantity": 1}], "method": "cash", "checkout_key": str(uuid4())}).json()["invoice"]["invoice_number"]
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as workers:
            numbers = list(workers.map(checkout, range(8)))
        self.assertEqual(len(set(numbers)), 8)
        self.assertEqual(self.request("GET", "products/" + product["id"]).json()["stock"], 12)

    def test_gst_credit_and_topup_use_exact_local_aggregates(self):
        self.register()
        self.request("PATCH", "business", json={"gst_registered": True, "gst_type": "regular", "gstin": "27AAPFU0939F1ZV"})
        customer = self.request("POST", "customers", json={"name": "Credit Customer", "credit_limit": 500}).json()
        product = self.request("POST", "products", json={"name": "Taxed Item", "price": 100, "stock": 3, "gst_rate": 18}).json()
        sale = self.request("POST", "pos/checkout", json={"customer_id": customer["id"], "items": [{"product_id": product["id"], "quantity": 2, "discount_percent": 10}], "discount_percent": 5, "allow_credit": True, "checkout_key": str(uuid4()), "expected_total": "201.78"}).json()
        self.assertEqual(sale["invoice"]["total_amount"], 201.78)
        self.request("POST", f"customers/{customer['id']}/payments", json={"amount": 100, "method": "cash"})
        invoice = self.request("GET", "invoices/" + sale["invoice"]["id"]).json()
        self.assertEqual((invoice["paid_amount"], invoice["balance_amount"]), (100, 101.78))
        self.assertEqual(self.request("GET", "products/" + product["id"]).json()["stock"], 1)
        self.request("GET", "analytics")
        self.request("GET", "customers", params={"has_due_balance": True})
        self.request("GET", "inventory/movements", params={"from_date": "2020-01-01", "to_date": "2099-01-01"})
        invalid = self.client.post("pos/quote", json={"items": [{"product_id": product["id"], "quantity": 0.0001}]})
        self.assertEqual(invalid.status_code, 422)

    def test_single_instance_and_forced_process_recovery(self):
        self.register()
        product = self.request("POST", "products", json={"name": "Durable Item", "price": 5, "stock": 2}).json()
        payload = {"items": [{"product_id": product["id"], "quantity": 1}], "method": "cash", "checkout_key": str(uuid4())}
        sale = self.request("POST", "pos/checkout", json=payload).json()
        command = [os.environ["BILLFLOW_TEST_API"]] if os.environ.get("BILLFLOW_TEST_API") else [sys.executable, str(Path(__file__).resolve().parents[1] / "desktop_entry.py")]
        second = subprocess.run(command + ["--data-dir", self.directory.name], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15)
        self.assertNotEqual(second.returncode, 0)
        self.assertIn("already running", second.stderr)
        self.process.kill()
        self.stop(expected=1 if os.name == "nt" else -9)
        self.start()
        login = self.request("POST", "auth/login", json={"email": "owner@example.com", "password": "Offline@1234"}).json()
        self.client.headers["Authorization"] = "Bearer " + login["access_token"]
        retried = self.request("POST", "pos/checkout", json=payload).json()
        self.assertEqual(retried["invoice"]["id"], sale["invoice"]["id"])
        self.assertEqual(self.request("GET", "products/" + product["id"]).json()["stock"], 1)

    def test_legacy_database_is_not_overwritten(self):
        self.stop()
        path = Path(self.directory.name) / "desktop.sqlite3"
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute("PRAGMA application_id=0")
        result = subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] / "desktop_entry.py"), "--data-dir", self.directory.name], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=15)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unrecognized database", result.stderr)
        # Cleanup expects a live sidecar; restore only this test fixture's marker.
        with closing(sqlite3.connect(path)) as connection, connection:
            connection.execute("PRAGMA application_id=1111903319")
        self.start()

    def test_first_launch_copies_legacy_data_and_keeps_login(self):
        self.stop()
        root = Path(self.directory.name)
        (root / 'desktop.sqlite3').unlink()
        legacy = root / 'billflow.sqlite3'
        salt = b's' * 32
        password_hash = 'pbkdf2$' + salt.hex() + '$' + hashlib.pbkdf2_hmac('sha256', b'Offline@1234', salt, 210000).hex()
        with closing(sqlite3.connect(legacy)) as connection, connection:
            connection.executescript('''
                CREATE TABLE businesses(id TEXT PRIMARY KEY,name TEXT,invoice_sequence INTEGER);
                CREATE TABLE users(id TEXT PRIMARY KEY,business_id TEXT,full_name TEXT,email TEXT,hashed_password TEXT,role TEXT);
                CREATE TABLE customers(id TEXT PRIMARY KEY,business_id TEXT,name TEXT);
                CREATE TABLE products(id TEXT PRIMARY KEY,business_id TEXT,name TEXT,price REAL,stock REAL);
                CREATE TABLE invoices(id TEXT PRIMARY KEY,business_id TEXT,customer_id TEXT,invoice_number TEXT,issue_date TEXT,status TEXT,subtotal REAL,taxable_amount REAL,tax_amount REAL,total_amount REAL,paid_amount REAL,balance_amount REAL);
                CREATE TABLE invoice_items(id TEXT PRIMARY KEY,invoice_id TEXT,product_id TEXT,description TEXT,quantity REAL,unit_price REAL,taxable_amount REAL,tax_amount REAL,line_total REAL);
                CREATE TABLE payments(id TEXT PRIMARY KEY,business_id TEXT,invoice_id TEXT,customer_id TEXT,amount REAL,method TEXT,status TEXT,stock_adjusted INTEGER);
                INSERT INTO businesses VALUES('b','Old shop',1);
                INSERT INTO customers VALUES('c','b','Old Customer');
                INSERT INTO products VALUES('p','b','Old Item',7.99,-1);
                INSERT INTO invoices VALUES('i','b','c','INV-2026-00001','2026-11-29','paid',23.97,23.97,0,23.97,23.97,0);
                INSERT INTO invoice_items VALUES('line','i','p','Old Item',3,7.99,23.97,0,23.97);
                INSERT INTO payments VALUES('payment','b','i','c',23.97,'cash','confirmed',1);
            ''')
            connection.execute("INSERT INTO users VALUES('u','b','Owner','owner@example.com',?,'owner')", (password_hash,))
        original = legacy.read_bytes()
        self.start()
        tokens = self.request('POST', 'auth/login', json={'email': 'owner@example.com', 'password': 'Offline@1234'}).json()
        self.client.headers['Authorization'] = 'Bearer ' + tokens['access_token']
        invoice = self.request('GET', 'invoices/i').json()
        self.assertEqual((invoice['id'], invoice['total_amount'], invoice['paid_amount']), ('i', 23.97, 23.97))
        self.assertEqual(self.request('GET', 'products/p').json()['stock'], -1)
        self.assertEqual(legacy.read_bytes(), original)
        with closing(sqlite3.connect(root / 'desktop.sqlite3')) as connection:
            self.assertTrue(connection.execute("SELECT hashed_password FROM users WHERE id='u'").fetchone()[0].startswith('$2'))
