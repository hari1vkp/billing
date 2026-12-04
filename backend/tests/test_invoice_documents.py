"""Document regressions: branding, financial snapshots, receipt clarity and paper size."""
import base64
from datetime import date, datetime
from decimal import Decimal as D
import io
import re
import shutil
import subprocess
from types import SimpleNamespace as N
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw
from pydantic import ValidationError

from app.schemas.business import BusinessUpdate
from app.schemas.display import DisplayData
from app.services.branding import embedded_logo
from app.services.pdf_service import THEMES, generate_invoice_html, generate_invoice_pdf


def sample_document(logo=True):
    raw = io.BytesIO()
    image = Image.new('RGB', (240, 120), 'white')
    draw = ImageDraw.Draw(image)
    draw.polygon([(30, 95), (55, 25), (80, 95), (65, 60), (100, 60), (125, 25), (150, 95)], fill='#6541c1')
    draw.text((164, 48), 'NS', fill='#24262b', font_size=28)
    image.save(raw, format='PNG')
    logo_url = 'data:image/png;base64,' + base64.b64encode(raw.getvalue()).decode() if logo else None
    business = N(name='Northstar Supply Co.', address='14 Market Road', city='Pune', state='Maharashtra', pincode='411001', phone='+91 98765 43210', email='hello@example.com', upi_id=None, upi_name=None, currency='INR', invoice_footer='Thank you for your business. Please retain this invoice.', logo_url=logo_url)
    customer = N(name='Aarav Enterprises', address='7 Station Road', city='Pune', state='Maharashtra', pincode='411004', phone='+91 91234 56789', email=None)
    items = [N(description='Precision desk lamp - adjustable warm light', hsn_code='9405', quantity=D('2'), unit_price=D('1499.50'), discount_amount=D('100'), gst_rate=D('18'), line_total=D('3420.82'), tax_amount=D('521.82')), N(description='Braided USB-C charging cable, 2 metres', hsn_code='8544', quantity=D('3'), unit_price=D('300'), discount_amount=D('0'), gst_rate=D('18'), line_total=D('1062'), tax_amount=D('162'))]
    invoice = N(invoice_number='INV-2026-0042', transaction_ref='POS-' + 'A' * 32, issue_date=date(2026, 11, 29), due_date=date(2026, 12, 6), status='partially_paid', gst_registered=True, gst_type='regular', supplier_gstin='27AAPFU0939F1ZV', customer_gstin='27ABCDE1234F1Z5', subtotal=D('3899'), discount_amount=D('100'), taxable_amount=D('3799'), tax_amount=D('683.82'), total_amount=D('4482.82'), paid_amount=D('1000'), balance_amount=D('3482.82'), items=items, notes='Please quote this invoice number with your payment.')
    payment = N(id='sample-payment', status='confirmed', payment_date=date(2026, 11, 29), created_at=datetime(2026, 11, 29, 10), method='cash', reference=invoice.transaction_ref, amount=D('1000'), extra_data={})
    return invoice, business, customer, [payment]


def pdf_text(pdf):
    return subprocess.run(['pdftotext', '-layout', '-', '-'], input=pdf, stdout=subprocess.PIPE, check=True).stdout.decode()


class InvoiceDocumentTests(unittest.TestCase):
    def test_logo_is_validated_normalized_and_display_safe(self):
        _, business, _, _ = sample_document()
        value = BusinessUpdate(logo_url=business.logo_url).logo_url
        self.assertIsNotNone(embedded_logo(value))
        self.assertEqual(DisplayData(shop_name='Shop', logo_url=value).logo_url, value)
        self.assertIsNone(BusinessUpdate(logo_url=None).logo_url)
        for logo in ['https://example.com/logo.png', '/etc/passwd', 'data:image/svg+xml;base64,PHN2Zz4=', 'data:image/png;base64,not-an-image', 'data:image/png;base64,' + 'A' * 2_800_000]:
            with self.subTest(logo=logo[:50]), self.assertRaises(ValidationError):
                BusinessUpdate(logo_url=logo)
        bomb = io.BytesIO()
        Image.new('RGB', (2200, 2200)).save(bomb, 'PNG')
        with self.assertRaises(ValidationError):
            BusinessUpdate(logo_url='data:image/png;base64,' + base64.b64encode(bomb.getvalue()).decode())

    def test_all_styles_have_embedded_branding_and_saved_totals(self):
        invoice, business, customer, payments = sample_document()
        before = (invoice.total_amount, invoice.balance_amount, invoice.items[0].line_total)
        for template in THEMES:
            with self.subTest(template=template):
                html = generate_invoice_html(invoice, business, customer, payments, template)
                pdf = generate_invoice_pdf(invoice, business, customer, payments, template)
                self.assertIn('alt="Business logo"', html)
                self.assertIn(b'/Subtype /Image', pdf)
                self.assertIn('3,420.82', html)  # saved amount after line discount and GST
                self.assertIn('4,482.82', html)
                self.assertEqual(html.count('Total (INR)'), 1)
                self.assertNotIn(invoice.transaction_ref, html)
                self.assertNotIn('Cash /', html)
                self.assertIn('Cash received', html)
                self.assertIn('Amount due', html)
                self.assertTrue(pdf.startswith(b'%PDF'))
                if template != 'thermal':
                    self.assertIn('.sheet:not(.thermal){aspect-ratio:210/297}', html)
                    self.assertIn('@page{size:A4 portrait;', html)
                    for width, height in re.findall(rb'/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)', pdf):
                        self.assertAlmostEqual(float(width), 210 * 72 / 25.4, places=3)
                        self.assertAlmostEqual(float(height), 297 * 72 / 25.4, places=3)
                if shutil.which('pdftotext'):
                    text = pdf_text(pdf)
                    for expected in ('3,420.82', '4,482.82', '3,482.82', 'Cash received', invoice.invoice_number):
                        self.assertIn(expected, text)
                    self.assertNotIn(invoice.transaction_ref, text)
        self.assertEqual(before, (invoice.total_amount, invoice.balance_amount, invoice.items[0].line_total))

    def test_thermal_is_80mm_content_height_with_no_redundant_subtotal(self):
        invoice, business, customer, payments = sample_document(False)
        invoice.gst_registered = False
        invoice.subtotal = invoice.total_amount = invoice.items[0].line_total = D('100')
        invoice.tax_amount = invoice.discount_amount = D('0')
        invoice.paid_amount, invoice.balance_amount = D('100'), D('0')
        invoice.status = 'paid'
        invoice.items = invoice.items[:1]
        invoice.items[0].discount_amount = 0
        invoice.items[0].quantity, invoice.items[0].unit_price = D('1'), D('100')
        invoice.items[0].gst_rate = invoice.items[0].tax_amount = D('0')
        payments[0].amount = D('100')
        invoice.notes = None
        pdf = generate_invoice_pdf(invoice, business, customer, payments, 'thermal')
        width, height = map(float, re.search(rb'/MediaBox\s*\[\s*0\s+0\s+([\d.]+)\s+([\d.]+)', pdf).groups())
        self.assertAlmostEqual(width, 80 * 72 / 25.4, places=3)
        self.assertLess(height, 170 * 72 / 25.4)
        self.assertEqual(len(re.findall(rb'/Type /Page\b', pdf)), 1)
        html = generate_invoice_html(invoice, business, customer, payments, 'thermal')
        self.assertIn('@page{size:auto;', html)
        self.assertNotIn('Subtotal', html)
        self.assertNotIn('Amount due', html)
        self.assertIn('aria-label="Business mark"', html)
        self.assertIn('Paid in full', html)
        for template in THEMES:
            self.assertNotIn('Due 06 Dec', generate_invoice_html(invoice, business, customer, payments, template))

    def test_history_reference_change_and_legal_tax_snapshot_are_preserved(self):
        invoice, business, customer, payments = sample_document()
        payments[0].method = 'upi'
        payments[0].reference = 'UTR-123456789012'
        payments.append(N(**{**payments[0].__dict__, 'id': 'cash-payment', 'method': 'cash', 'reference': invoice.transaction_ref, 'extra_data': {'cash_tendered': 1200, 'change_given': 200}}))
        business.gstin = None  # historical invoice registration must still print
        for template in THEMES:
            html = generate_invoice_html(invoice, business, customer, payments, template)
            self.assertIn('UTR-123456789012', html)
            self.assertIn('Change returned', html)
            self.assertIn(invoice.supplier_gstin, html)
            hidden = generate_invoice_html(invoice, business, customer, payments, template, False)
            self.assertNotIn(invoice.supplier_gstin, hidden)
            self.assertIn('4,482.82', hidden)
        invoice.gst_type = 'composition'
        self.assertIn('Composition taxable person', generate_invoice_html(invoice, business, customer, payments))
        invoice.status = 'cancelled'
        cancelled = generate_invoice_html(invoice, business, customer, payments)
        self.assertIn('CANCELLED - not a payment receipt', cancelled)
        self.assertNotIn('Amount due', cancelled)

    def test_legacy_logo_never_reads_network_or_local_files_and_markup_is_escaped(self):
        invoice, business, customer, payments = sample_document()
        invoice.notes = '<script>alert(1)</script>'
        invoice.items[0].description = '<img src="https://example.invalid/private"/>'
        for logo in ('https://example.invalid/logo.png', '/etc/passwd', 'file:///etc/passwd'):
            business.logo_url = logo
            with patch('urllib.request.urlopen', side_effect=AssertionError('Network access forbidden')):
                html = generate_invoice_html(invoice, business, customer, payments)
                pdf = generate_invoice_pdf(invoice, business, customer, payments)
            self.assertIn('&lt;script&gt;', html)
            self.assertNotIn('<script>', html)
            self.assertNotIn('<img src="https:', html)
            self.assertIn('aria-label="Business mark"', html)
            self.assertTrue(pdf.startswith(b'%PDF'))

    def test_long_rows_and_multi_page_documents_do_not_fail_layout(self):
        invoice, business, customer, payments = sample_document()
        invoice.items[0].description = 'Long product description & special <characters> ' * 6
        invoice.items *= 40
        business.name = 'A business with a considerably longer name that still needs to fit'
        payments[0].method, payments[0].reference = 'upi', '9' * 100
        for template in THEMES:
            with self.subTest(template=template):
                pdf = generate_invoice_pdf(invoice, business, customer, payments, template)
                if template != 'thermal':
                    self.assertGreater(len(re.findall(rb'/Type /Page\b', pdf)), 1)
                self.assertTrue(pdf.startswith(b'%PDF'))
