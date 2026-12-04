from io import BytesIO
from xml.sax.saxutils import escape
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
    Image,
)
from reportlab.lib.styles import getSampleStyleSheet
from app.models.business import Business
from app.models.invoice import Invoice, InvoiceItem
from app.models.customer import Customer
from app.services.return_service import describe
from app.services.branding import embedded_logo


def generate(db, note):
    invoice = db.get(Invoice, note.invoice_id)
    business = db.get(Business, note.business_id)
    customer = db.get(Customer, invoice.customer_id)
    out = BytesIO()
    styles = getSampleStyleSheet()
    p = lambda value: Paragraph(escape(str(value)), styles["BodyText"])
    story = []
    logo = embedded_logo(business.logo_url)
    if logo:
        image = Image(BytesIO(logo))
        image._restrictSize(100, 50)
        story.append(image)
    story += [
        Paragraph("Credit note", styles["Title"]),
        p(business.name),
        p(note.number + " | " + str(note.issue_date)),
        p("Original invoice: " + invoice.invoice_number),
        p("Customer: " + customer.name),
        p("Reason: " + note.reason),
        Spacer(1, 16),
    ]
    if invoice.supplier_gstin:
        story.append(p("Supplier GSTIN: " + invoice.supplier_gstin))
    if invoice.customer_gstin:
        story.append(p("Customer GSTIN: " + invoice.customer_gstin))
    data = describe(db, note)
    rows = [["Returned item", "Quantity", "Credit", "Tax included"]]
    for line in data["items"]:
        item = db.get(InvoiceItem, line["invoice_item_id"])
        rows.append(
            [
                p(item.description),
                str(line["quantity"]),
                f"{line['amount']:.2f}",
                f"{line['tax']:.2f}",
            ]
        )
    table = Table(rows, colWidths=[260, 65, 80, 90], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("LINEBELOW", (0, 0), (-1, 0), 1, "#777777"),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    story += [
        table,
        Spacer(1, 16),
        p(f"Total credit ({business.currency}): {note.total:.2f}"),
        p(f"Settled: {data['settled']:.2f}"),
        p(f"Available for refund/exchange: {data['available']:.2f}"),
        p(
            "This is a credit-note record. Refunds are recorded manually; no bank transfer is performed by BillFlow."
        ),
    ]
    SimpleDocTemplate(out).build(story)
    return out.getvalue()
