"""Offline invoice documents. All displayed amounts come from the saved invoice."""
import base64
import io
import re
from decimal import Decimal
from html import escape
from typing import Literal

from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import (
    BaseDocTemplate, Flowable, Frame, HRFlowable, Image, KeepTogether,
    PageTemplate, Paragraph, Spacer, Table, TableStyle,
)

from app.core.gst import collects_gst
from app.services.branding import business_initials, embedded_logo
from app.services.upi_service import generate_qr_png, invoice_upi_uri

InvoiceTemplate = Literal["studio", "ledger", "minimal", "thermal"]
THEMES = {
    "studio": ("#6541C1", "#F2EEF9", "Helvetica-Bold"),
    "ledger": ("#202B35", "#F0F2F3", "Times-Bold"),
    "minimal": ("#24262B", "#FFFFFF", "Helvetica-Bold"),
    "thermal": ("#000000", "#FFFFFF", "Helvetica-Bold"),
}
INK, MUTED, RULE = "#24262B", "#626771", "#DEE1E6"


def _number(value):
    return f"{Decimal(str(value or 0)):,.2f}"


def _quantity(value):
    text = format(Decimal(str(value or 0)), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _date(value):
    return value.strftime("%d %b %Y") if value else ""


def _tax(invoice, show_gst):
    registered = invoice.gst_registered if invoice.gst_registered is not None else bool(invoice.tax_amount)
    composition = registered and invoice.gst_type == "composition"
    title = "Bill of supply" if composition else "Tax invoice" if registered else "Invoice"
    return registered and show_gst, collects_gst(registered and show_gst, invoice.gst_type), composition, title


def _status(invoice):
    if invoice.status in {"draft", "cancelled"}:
        return invoice.status.title()
    return "Paid in full" if invoice.balance_amount <= 0 else "Part payment" if invoice.paid_amount > 0 else "Payment due"


def _summary(invoice, show_tax):
    rows = []
    if invoice.discount_amount or (show_tax and invoice.tax_amount):
        rows.append(("Subtotal", _number(invoice.subtotal)))
    if invoice.discount_amount:
        rows.append(("Discounts", "- " + _number(invoice.discount_amount)))
    if show_tax and invoice.tax_amount:
        rows.append(("GST", _number(invoice.tax_amount)))
    credit=getattr(invoice,"credited_amount",0) or 0
    if credit:
        rows.extend([("Credit notes", "- "+_number(credit)),("Net sale",_number(invoice.total_amount-credit))])
    return rows


def _payments(invoice, payments):
    rows = []
    confirmed = sorted((p for p in (payments or []) if p.status == "confirmed"), key=lambda p: (p.payment_date or p.created_at.date(), p.created_at, p.id))
    for p in confirmed:
        label = {"cash": "Cash received", "upi": "UPI payment", "bank_transfer": "Bank transfer", "card": "Card payment"}.get(p.method, p.method.replace("_", " ").title())
        if p.amount >= 0 and p.method=="other" and (p.extra_data or {}).get("credit_note_id"): label="Exchange credit applied"
        if p.amount < 0: label = "Credit transferred" if p.method=="other" else "Refund paid ("+p.method.replace("_"," ")+")"
        reference = p.reference or ""
        if p.method == "cash" or reference in {invoice.invoice_number, getattr(invoice, "transaction_ref", None)} or re.fullmatch(r"POS-[\dA-Fa-f-]{10,36}", reference):
            reference = ""
        rows.append((label, _number(p.amount), reference, _date(p.payment_date or p.created_at.date())))
        metadata = p.extra_data or {}
        if p.method == "cash" and metadata.get("change_given"):
            if metadata.get("cash_tendered") is not None:
                rows.append(("Cash tendered", _number(metadata["cash_tendered"]), "", ""))
            rows.append(("Change returned", _number(metadata["change_given"]), "", ""))
    if not confirmed and invoice.paid_amount:
        rows.append(("Amount paid", _number(invoice.paid_amount), "", ""))
    return rows


def _address(entity):
    return [p for p in [entity.address, " ".join(filter(None, [entity.city, entity.state, entity.pincode])), entity.phone, entity.email] if p]


def _item_detail(item, registered, show_tax, skus=None):
    details = []
    sku = (skus or {}).get(getattr(item, "product_id", None))
    if sku:
        details.append(f"SKU {sku}")
    if registered and item.hsn_code:
        details.append(f"HSN/SAC {item.hsn_code}")
    if show_tax:
        details.append(f"GST {_quantity(item.gst_rate)}%")
    return " · ".join(details)


class _Monogram(Flowable):
    def __init__(self, name, size, color):
        Flowable.__init__(self)
        self.width = self.height = size
        self.name, self.color = business_initials(name), colors.HexColor(color)

    def draw(self):
        self.canv.setStrokeColor(self.color)
        self.canv.setFillColor(self.color)
        self.canv.setLineWidth(1)
        self.canv.roundRect(0, 0, self.width, self.height, 4, fill=0)
        self.canv.setFont("Helvetica-Bold", self.width * 0.36)
        self.canv.drawCentredString(self.width / 2, self.height * 0.37, self.name)


def _pdf_logo(business, thermal, color):
    raw = embedded_logo(getattr(business, "logo_url", None))
    if raw:
        with PILImage.open(io.BytesIO(raw)) as source:
            if thermal:
                background = PILImage.new("RGBA", source.size, "white")
                source = PILImage.alpha_composite(background, source.convert("RGBA")).convert("L")
            output = io.BytesIO()
            source.save(output, format="PNG")
            width, height = source.size
        ratio = min((26 if thermal else 34) * mm / width, (8 if thermal else 16) * mm / height)
        return Image(io.BytesIO(output.getvalue()), width=width * ratio, height=height * ratio)
    return _Monogram(business.name, (8 if thermal else 15) * mm, color)


def generate_invoice_pdf(invoice, business, customer, payments=None, template: InvoiceTemplate = "studio", show_gst: bool = True, skus=None) -> bytes:
    if template not in THEMES:
        raise ValueError("Unknown invoice template")
    thermal = template == "thermal"
    accent, tint, heading_font = THEMES[template]
    registered, show_tax, composition, title = _tax(invoice, show_gst)
    has_due = invoice.balance_amount > 0 and invoice.status not in {"draft", "cancelled"}
    currency = escape(business.currency)
    width = (72 if thermal else 178) * mm
    size = 8 if thermal else 9
    body = ParagraphStyle("body", fontName="Helvetica", fontSize=size, leading=size * 1.4, textColor=colors.HexColor(INK), splitLongWords=True)
    small = ParagraphStyle("small", parent=body, fontSize=7 if thermal else 8, leading=9 if thermal else 10, textColor=colors.HexColor("#333333" if thermal else MUTED))
    right = ParagraphStyle("right", parent=body, alignment=TA_RIGHT)
    center = ParagraphStyle("center", parent=body, alignment=TA_CENTER)
    heading = ParagraphStyle("heading", parent=body, fontName=heading_font, fontSize=10.5 if thermal else 19, leading=14 if thermal else 23)
    total = ParagraphStyle("total", parent=right, fontName="Helvetica-Bold", fontSize=12 if thermal else 15, leading=17 if thermal else 21, textColor=colors.HexColor(accent))
    p = lambda text, style=body: Paragraph(text, style)
    rule = lambda: HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#999999" if thermal else RULE), spaceBefore=3 if thermal else 5, spaceAfter=3 if thermal else 5)

    def table(rows, widths, *, padding=0):
        result = Table(rows, colWidths=widths, hAlign="LEFT", splitByRow=1, splitInRow=1)
        result.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), padding), ("RIGHTPADDING", (0, 0), (-1, -1), padding),
            ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
        ]))
        return result

    logo = _pdf_logo(business, thermal, accent)
    contact = "<br/>".join(escape(part) for part in _address(business))
    supplier = f"<br/>GSTIN {escape(invoice.supplier_gstin)}" if registered and invoice.supplier_gstin else ""
    story = []
    if thermal:
        contact = escape(", ".join(filter(None, [business.address, business.city])))
        if business.phone:
            contact += "<br/>" + escape(business.phone)
        logo.hAlign = "CENTER"
        story += [logo, Spacer(1, 3), p(escape(business.name), ParagraphStyle("shop", parent=heading, alignment=TA_CENTER)), p(contact + supplier, ParagraphStyle("contact", parent=small, alignment=TA_CENTER)), rule()]
        story += [p(f"<b>{escape(title)} · {escape(invoice.invoice_number)}</b>", center), p(_date(invoice.issue_date), ParagraphStyle("date", parent=small, alignment=TA_CENTER)), Spacer(1, 3), p(f"Customer: {escape(customer.name)}", small)]
        if registered and invoice.customer_gstin:
            story.append(p(f"Customer GSTIN: {escape(invoice.customer_gstin)}", small))
    else:
        if template == "studio":
            story += [HRFlowable(width="100%", thickness=3, color=colors.HexColor(accent)), Spacer(1, 15)]
        merchant = [p(escape(business.name), heading), p(contact + supplier, small)]
        brand = table([[logo, merchant]], [40 * mm, width * 0.66 - 40 * mm])
        meta = p(f'<font color="{accent}"><b>{escape(title.upper())}</b></font><br/><b>{escape(invoice.invoice_number)}</b><br/>Issued {_date(invoice.issue_date)}', right)
        if template == "ledger":
            logo.hAlign = "CENTER"
            story += [logo, Spacer(1, 5), p(escape(business.name), ParagraphStyle("letterhead", parent=heading, alignment=TA_CENTER)), p(contact.replace("<br/>", " · ") + supplier, ParagraphStyle("letterhead-contact", parent=small, alignment=TA_CENTER)), rule(), table([[p(f"<b>{escape(title.upper())}</b>"), p(f"{escape(invoice.invoice_number)} · {_date(invoice.issue_date)}", right)]], [width * 0.4, width * 0.6]), Spacer(1, 8)]
        else:
            story += [table([[brand, meta]], [width * 0.66, width * 0.34]), Spacer(1, 13), rule()]
        customer_lines = "<br/>".join(escape(part) for part in _address(customer))
        customer_tax = f"<br/>GSTIN {escape(invoice.customer_gstin)}" if registered and invoice.customer_gstin else ""
        details = p(f'<font color="{MUTED}" size="8">BILLED TO</font><br/><b>{escape(customer.name)}</b><br/>{customer_lines}{customer_tax}')
        due = f"<br/>Due {_date(invoice.due_date)}" if has_due and invoice.due_date else ""
        story += [table([[details, p(f"<b>{escape(_status(invoice))}</b>{due}", right)]], [width * 0.66, width * 0.34]), Spacer(1, 13)]
    if composition:
        story += [p("Composition taxable person, not eligible to collect tax on supplies", small), Spacer(1, 5)]
    if invoice.status in {"draft", "cancelled"}:
        story += [p(f"<b>{invoice.status.upper()} - not a payment receipt</b>", center), Spacer(1, 5)]

    if thermal or template == "minimal":
        item_rows = [[p("<b>Items</b>", small), p("<b>Amount</b>", right)]]
        for item in invoice.items:
            detail = f"{_quantity(item.quantity)} × {_number(item.unit_price)}"
            if item.discount_amount:
                detail += f" · discount {_number(item.discount_amount)}"
            tax_detail = _item_detail(item, registered, show_tax, None if thermal else skus)
            item_rows.append([p(f"<b>{escape(item.description)}</b><br/><font size='7'>{escape(detail)}{('<br/>' + escape(tax_detail)) if tax_detail else ''}</font>"), p(_number(item.line_total), right)])
        items = table(item_rows, [width * (0.73 if thermal else 0.78), width * (0.27 if thermal else 0.22)])
        if not thermal:
            items.repeatRows = 1
            items.setStyle(TableStyle([("TOPPADDING", (0, 0), (-1, -1), 9), ("BOTTOMPADDING", (0, 0), (-1, -1), 9)]))
    else:
        discounted = any(item.discount_amount for item in invoice.items)
        headers = ["#", "Description", "Qty", "Rate", *(["Discount"] if discounted else []), "Amount"]
        item_rows = [[p(f"<b>{label}</b>", small if idx < 2 else ParagraphStyle(f"header{idx}", parent=small, alignment=TA_RIGHT)) for idx, label in enumerate(headers)]]
        for index, item in enumerate(invoice.items, 1):
            detail = _item_detail(item, registered, show_tax, skus)
            item_rows.append([p(str(index), small), p(escape(item.description) + (f'<br/><font size="7" color="{MUTED}">{escape(detail)}</font>' if detail else "")), p(_quantity(item.quantity), right), p(_number(item.unit_price), right), *([p(_number(item.discount_amount), right)] if discounted else []), p(f"<b>{_number(item.line_total)}</b>", right)])
        ratios = (0.045, 0.385, 0.08, 0.16, 0.14, 0.19) if discounted else (0.045, 0.525, 0.08, 0.16, 0.19)
        items = table(item_rows, [width * ratio for ratio in ratios], padding=5)
        items.repeatRows = 1
        items.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(tint)), ("LINEBELOW", (0, 0), (-1, 0), 0.8, colors.HexColor(accent)), ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
        if template == "ledger":
            items.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor(RULE)), ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor(RULE))]))
    items.setStyle(TableStyle([("LINEBELOW", (0, 1), (-1, -1), 0.35, colors.HexColor(RULE))]))
    story += [Spacer(1, 5), items, Spacer(1, 8)]
    summary_width = width if thermal else width * 0.52
    summary = [[p(label, small), p(value, right)] for label, value in _summary(invoice, show_tax)]
    total_label="Original total" if getattr(invoice,"credited_amount",0) else "Total"
    summary.append([p(f"<b>{total_label} ({currency})</b>", body), p(_number(invoice.total_amount), total)])
    totals = table(summary, [summary_width * 0.52, summary_width * 0.48], padding=4 if not thermal else 0)
    totals.setStyle(TableStyle([("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.HexColor(accent)), ("TOPPADDING", (0, -1), (-1, -1), 4 if thermal else 7), ("BOTTOMPADDING", (0, -1), (-1, -1), 4 if thermal else 7)]))
    if not thermal:
        totals.hAlign = "RIGHT"
    story += [KeepTogether([totals]) if not thermal else totals, Spacer(1, 5)]

    payment_rows = []
    for label, amount, reference, day in _payments(invoice, payments):
        extra = f"<br/><font size='7' color='{MUTED}'>{escape(day)}</font>" if day and not thermal else ""
        if reference:
            extra += f"<br/><font size='7'>Payment reference: {escape(reference)}</font>"
        payment_rows.append([p(escape(label) + extra, small), p(amount, right)])
    if has_due:
        payment_rows.append([p("<b>Amount due</b>"), p(f"<b>{_number(invoice.balance_amount)}</b>", right)])
        if thermal and invoice.due_date:
            payment_rows.append([p("Pay by", small), p(_date(invoice.due_date), right)])
    if payment_rows:
        story += [table(payment_rows, [width * 0.68, width * 0.32]), Spacer(1, 4)]
    if thermal and invoice.balance_amount <= 0:
        story.append(p(escape(_status(invoice)), center))
    if invoice.notes:
        story += [Spacer(1, 5), p(f"<b>Note:</b> {escape(invoice.notes)}", small)]
    if business.upi_id and has_due:
        qr = Image(io.BytesIO(generate_qr_png(invoice_upi_uri(business, invoice))), width=(23 if thermal else 29) * mm, height=(23 if thermal else 29) * mm)
        if thermal:
            qr.hAlign = "CENTER"
            story += [Spacer(1, 5), p("Scan to pay the amount due", center), qr, p(escape(business.upi_id), center)]
        else:
            story += [Spacer(1, 8), table([[qr, p(f"<b>Scan to pay {currency} {_number(invoice.balance_amount)}</b><br/>UPI: {escape(business.upi_id)}<br/>{escape(business.upi_name or business.name)}")]], [35 * mm, width - 35 * mm])]
    story += [rule(), p(escape(business.invoice_footer or "Thank you for your business."), ParagraphStyle("footer", parent=small, alignment=TA_CENTER))]
    buffer = io.BytesIO()
    if thermal:
        measurement = Canvas(io.BytesIO())
        height = sum(flowable.wrapOn(measurement, width, 1_000_000)[1] + flowable.getSpaceBefore() + flowable.getSpaceAfter() for flowable in story) + 10 * mm
        pagesize, margin, top, bottom = (80 * mm, max(50 * mm, min(height, 4000 * mm))), 4 * mm, 4 * mm, 4 * mm
    else:
        pagesize, margin, top, bottom = A4, 16 * mm, 16 * mm, 18 * mm
    doc = BaseDocTemplate(buffer, pagesize=pagesize, leftMargin=margin, rightMargin=margin, topMargin=top, bottomMargin=bottom, title=f"{title} {invoice.invoice_number}", author=business.name)

    def page_footer(canvas, document):
        if not thermal:
            canvas.saveState()
            canvas.setFont("Helvetica", 7)
            canvas.setFillColor(colors.HexColor(MUTED))
            canvas.drawRightString(pagesize[0] - margin, 9 * mm, f"Page {document.page}")
            canvas.restoreState()

    doc.addPageTemplates(PageTemplate(id="invoice", frames=[Frame(margin, bottom, width, pagesize[1] - top - bottom, leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)], onPage=page_footer))
    doc.build(story)
    return buffer.getvalue()


def generate_invoice_html(invoice, business, customer, payments=None, template: InvoiceTemplate = "studio", show_gst: bool = True, skus=None) -> str:
    if template not in THEMES:
        raise ValueError("Unknown invoice template")
    thermal = template == "thermal"
    accent, tint, _ = THEMES[template]
    registered, show_tax, composition, title = _tax(invoice, show_gst)
    has_due = invoice.balance_amount > 0 and invoice.status not in {"draft", "cancelled"}
    raw = embedded_logo(getattr(business, "logo_url", None))
    logo = f'<img class="logo" alt="Business logo" src="data:image/png;base64,{base64.b64encode(raw).decode()}"/>' if raw else f'<span class="monogram" aria-label="Business mark">{escape(business_initials(business.name))}</span>'
    contact = "<br/>".join(escape(part) for part in _address(business))
    supplier = f"<br/>GSTIN {escape(invoice.supplier_gstin)}" if registered and invoice.supplier_gstin else ""
    customer_tax = f"<br/>GSTIN {escape(invoice.customer_gstin)}" if registered and invoice.customer_gstin else ""
    customer_contact = "<br/>".join(escape(part) for part in _address(customer))
    due = f"<br/>Due {_date(invoice.due_date)}" if has_due and invoice.due_date else ""
    currency = escape(business.currency)
    header = f'<header><div class="merchant">{logo}<div><h1>{escape(business.name)}</h1><div class="muted contact">{contact}{supplier}</div></div></div><div class="document"><h2>{escape(title)}</h2><b>{escape(invoice.invoice_number)}</b><div class="muted">Issued {_date(invoice.issue_date)}</div></div></header>'
    billed = f'<section class="billed"><div><div class="eyebrow">Billed to</div><b>{escape(customer.name)}</b><div class="muted">{customer_contact}{customer_tax}</div></div><div class="document"><b>{escape(_status(invoice))}</b>{due}</div></section>'
    if thermal:
        contact = escape(", ".join(filter(None, [business.address, business.city]))) + (f"<br/>{escape(business.phone)}" if business.phone else "")
        header = f'<header>{logo}<h1>{escape(business.name)}</h1><div class="muted contact">{contact}{supplier}</div></header><section class="receipt-meta"><b>{escape(title)} · {escape(invoice.invoice_number)}</b><div class="muted">{_date(invoice.issue_date)}</div></section>'
        billed = f'<div class="receipt-customer">Customer: {escape(customer.name)}{customer_tax}</div>'
    elif template == "ledger":
        header = f'<header class="letterhead">{logo}<h1>{escape(business.name)}</h1><div class="muted contact">{contact.replace("<br/>", " · ")}{supplier}</div></header><div class="ledger-meta"><b>{escape(title.upper())}</b><span>{escape(invoice.invoice_number)} · {_date(invoice.issue_date)}</span></div>'
    discounted = not thermal and any(item.discount_amount for item in invoice.items)
    headings = ('<th>Items</th><th>Amount</th>' if thermal or template == 'minimal' else '<th>#</th><th>Description</th><th>Qty</th><th>Rate</th>' + ('<th>Discount</th>' if discounted else '') + '<th>Amount</th>')
    rows = []
    for index, item in enumerate(invoice.items, 1):
        detail = _item_detail(item, registered, show_tax, None if thermal else skus)
        if thermal or template == 'minimal':
            info = f"{_quantity(item.quantity)} × {_number(item.unit_price)}"
            if item.discount_amount:
                info += f" · discount {_number(item.discount_amount)}"
            description = f'<b>{escape(item.description)}</b><small>{escape(info)}</small>' + (f'<small>{escape(detail)}</small>' if detail else '')
            rows.append(f'<tr><td>{description}</td><td>{_number(item.line_total)}</td></tr>')
        else:
            rows.append(f'<tr><td>{index}</td><td>{escape(item.description)}' + (f'<small>{escape(detail)}</small>' if detail else '') + f'</td><td>{_quantity(item.quantity)}</td><td>{_number(item.unit_price)}</td>' + (f'<td>{_number(item.discount_amount)}</td>' if discounted else '') + f'<td><b>{_number(item.line_total)}</b></td></tr>')
    summary = ''.join(f'<div><span>{label}</span><span>{value}</span></div>' for label, value in _summary(invoice, show_tax))
    total_label="Original total" if getattr(invoice,"credited_amount",0) else "Total"
    summary += f'<div class="grand"><b>{total_label} ({currency})</b><strong>{_number(invoice.total_amount)}</strong></div>'
    paid = []
    for label, amount, reference, day in _payments(invoice, payments):
        extra = f'<small>{escape(day)}</small>' if day and not thermal else ''
        if reference:
            extra += f'<small>Payment reference: {escape(reference)}</small>'
        paid.append(f'<div><span>{escape(label)}{extra}</span><span>{amount}</span></div>')
    if has_due:
        paid.append(f'<div class="balance"><b>Amount due</b><b>{_number(invoice.balance_amount)}</b></div>')
        if thermal and invoice.due_date:
            paid.append(f'<div><span>Pay by</span><span>{_date(invoice.due_date)}</span></div>')
    payment_html = f'<section class="payments">{"".join(paid)}</section>' if paid else ''
    if thermal and invoice.balance_amount <= 0:
        payment_html += f'<div class="status">{escape(_status(invoice))}</div>'
    notice = '<p class="notice">Composition taxable person, not eligible to collect tax on supplies</p>' if composition else ''
    if invoice.status in {'draft', 'cancelled'}:
        notice += f'<p class="notice"><b>{invoice.status.upper()} - not a payment receipt</b></p>'
    note = f'<p class="note"><b>Note:</b> {escape(invoice.notes)}</p>' if invoice.notes else ''
    qr = ''
    if business.upi_id and has_due:
        encoded = base64.b64encode(generate_qr_png(invoice_upi_uri(business, invoice))).decode()
        qr = f'<section class="pay-qr"><img alt="UPI payment QR code" src="data:image/png;base64,{encoded}"/><div><b>Scan to pay {currency} {_number(invoice.balance_amount)}</b><br/>{escape(business.upi_id)}<br/>{escape(business.upi_name or business.name)}</div></section>'
    return f'''<!doctype html><html><head><meta charset="utf-8"/><meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'"/><meta name="viewport" content="width=device-width,initial-scale=1"/><title>{escape(invoice.invoice_number)}</title>
<style>
:root{{--accent:{accent};--tint:{tint};color-scheme:light}}*{{box-sizing:border-box}}
body{{margin:0;background:white;color:{INK};font:12px/1.5 Arial,Helvetica,sans-serif;font-variant-numeric:tabular-nums}}
.sheet{{max-width:794px;padding:40px;margin:auto;overflow-wrap:anywhere}}
.sheet:not(.thermal){{aspect-ratio:210/297}}
header{{display:flex;justify-content:space-between;gap:22px;padding-bottom:20px;border-bottom:1px solid {RULE}}}
.merchant{{display:flex;align-items:flex-start;gap:16px;min-width:0}}
h1{{font-size:23px;line-height:1.2;margin:0 0 6px;letter-spacing:-.5px}}
h2{{font-size:12px;text-transform:uppercase;letter-spacing:1.2px;margin:0 0 6px;color:var(--accent)}}
.document{{text-align:right;flex:0 0 30%}}
.muted,small{{color:{MUTED}}}
.contact{{font-size:11px}}
.logo{{width:110px;height:58px;object-fit:contain;flex-shrink:0}}
.monogram{{border:1.5px solid var(--accent);color:var(--accent);width:54px;height:54px;display:inline-flex;align-items:center;justify-content:center;font-weight:bold;font-size:21px;border-radius:6px;flex-shrink:0}}
.billed{{display:flex;justify-content:space-between;gap:24px;margin:20px 0}}
.eyebrow{{font-size:10px;text-transform:uppercase;letter-spacing:1px;color:{MUTED};margin-bottom:4px}}
table{{width:100%;border-collapse:collapse;table-layout:fixed}}
th,td{{text-align:right;padding:10px 6px;border-bottom:1px solid {RULE};vertical-align:top}}
th{{font-size:10px;background:var(--tint);color:{INK};border-bottom-color:var(--accent)}}th:first-child,td:first-child{{width:5%;text-align:left}}th:nth-child(2),td:nth-child(2){{width:{'38%' if discounted else '49%'};text-align:left}}
small{{display:block;font-size:10px;line-height:1.5;margin-top:3px}}
.summary{{margin:20px 0 16px auto;width:53%;break-inside:avoid}}
.summary>div,.payments>div{{display:flex;justify-content:space-between;gap:12px;padding:3px 0}}
.grand{{border-top:1px solid var(--accent);margin-top:7px;padding-top:10px!important;align-items:baseline}}
.grand strong{{font-size:23px;color:var(--accent);letter-spacing:-.5px}}
.payments{{border-top:1px solid {RULE};padding-top:8px}}
.payments small{{margin:0}}
.balance{{margin-top:4px}}
.note,.notice{{font-size:11px}}
footer{{border-top:1px solid {RULE};margin-top:20px;padding-top:10px;text-align:center;color:{MUTED};font-size:10px}}
.pay-qr{{display:flex;gap:14px;align-items:center;font-size:11px;margin-top:16px;break-inside:avoid}}
.pay-qr img{{width:100px;height:100px}}tr{{break-inside:avoid}}thead{{display:table-header-group}}
.studio{{border-top:4px solid var(--accent)}}
.ledger h1{{font-family:Georgia,'Times New Roman',serif;font-size:26px}}
.ledger header{{border-bottom:2px solid var(--accent)}}
.letterhead{{display:block;text-align:center}}
.letterhead .logo{{display:block;margin:0 auto 7px}}
.ledger-meta{{display:flex;justify-content:space-between;gap:12px;padding-top:12px;font-size:11px}}
.ledger td{{border:1px solid #DEE1E6}}
.minimal header{{padding-bottom:16px}}
.minimal th:first-child,.minimal td:first-child{{width:78%;text-align:left}}
.minimal th:nth-child(2),.minimal td:nth-child(2){{width:22%;text-align:right}}
.minimal .summary{{width:49%}}
.thermal{{width:80mm;max-width:none;padding:4mm;color:black;font-size:11px;line-height:1.35}}
.thermal header{{display:block;text-align:center;padding-bottom:8px;border-bottom:1px dashed #888}}
.thermal .logo{{display:block;margin:0 auto 5px;width:26mm;height:8mm;filter:grayscale(1)}}
.thermal .monogram{{width:8mm;height:8mm;font-size:14px;margin-bottom:5px;border-color:black;color:black}}
.thermal h1{{font-size:14px;letter-spacing:0;margin-bottom:4px}}
.thermal .contact{{font-size:9px;color:#333}}
.receipt-meta{{text-align:center;margin:8px 0 6px}}
.receipt-meta .muted{{font-size:10px;color:#333}}
.receipt-customer{{font-size:10px;margin-bottom:7px}}
.thermal th,.thermal td{{padding:5px 0;font-size:11px;border-bottom:1px dotted #bbb}}
.thermal th:first-child,.thermal td:first-child{{width:73%;text-align:left;padding-right:7px}}
.thermal th:nth-child(2),.thermal td:nth-child(2){{width:27%;text-align:right}}
.thermal th{{font-size:9px;background:white}}
.thermal small{{font-size:9px;color:#333;margin-top:2px}}
.thermal .summary{{width:100%;margin:8px 0}}
.thermal .grand{{padding-top:6px!important;margin-top:5px}}
.thermal .grand strong{{font-size:17px;color:black}}
.thermal .payments{{font-size:10px;border-top:1px dashed #888;padding-top:5px}}
.thermal .payments>div{{padding:2px 0}}
.status{{text-align:center;font-size:10px;margin-top:5px}}
.thermal footer{{border-top:1px dashed #888;margin-top:8px;padding-top:6px;font-size:9px;color:black}}
.thermal .note,.thermal .notice{{font-size:9px;margin:6px 0}}
.thermal .pay-qr{{display:block;text-align:center;margin-top:7px;font-size:9px}}
.thermal .pay-qr img{{display:block;width:23mm;height:23mm;margin:auto}}
@page{{size:{'auto' if thermal else 'A4 portrait'};margin:0}}@media print{{.sheet{{aspect-ratio:auto;max-width:none;width:{'80mm' if thermal else '210mm'};padding:{'4mm' if thermal else '16mm'};margin:0}}}}@media(max-width:600px){{.sheet:not(.thermal){{padding:20px}}
.merchant{{gap:9px}}
.logo{{width:70px}}
h1{{font-size:18px}}
.summary{{width:65%}}}}
</style></head><body><article class="sheet {template}">{header}{billed}{notice}<table><thead><tr>{headings}</tr></thead><tbody>{''.join(rows)}</tbody></table><section class="summary">{summary}</section>{payment_html}{note}{qr}<footer>{escape(business.invoice_footer or 'Thank you for your business.')}</footer></article></body></html>'''
