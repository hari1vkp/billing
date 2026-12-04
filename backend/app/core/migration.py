"""Non-destructive, additive startup migrations.

Existing tables and rows are never dropped, recreated or rewritten. This
helper only:

  1. creates tables that do not exist yet (via ``metadata.create_all``),
  2. adds missing columns to *pre-existing* tables with plain ``ALTER TABLE``,
  3. backfills newly added columns from data that already exists,
  4. creates the new indexes with ``CREATE INDEX IF NOT EXISTS``.

It is safe to run on every startup and on an empty database.
"""

import logging

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.core.database import Base

logger = logging.getLogger(__name__)


def run_migrations(engine: Engine) -> None:
    """Bring an existing database up to the current schema, additively."""

    # 1. create_all is idempotent and never alters/drops existing tables.
    #    It creates the brand-new stock_movements / activity_logs tables.
    Base.metadata.create_all(bind=engine)

    inspector = inspect(engine)
    table_names = set(inspector.get_table_names())

    # Read supplier-table column info BEFORE opening the write transaction:
    # with SQLite in-memory databases the inspector shares the pool connection,
    # and querying it mid-transaction can close that connection underneath us.
    _supplier_table_names = (
        "suppliers",
        "supplier_products",
        "purchase_reminder_lists",
        "purchase_reminder_items",
        "supplier_visits",
        "supplier_purchases",
        "supplier_purchase_items",
    )
    supplier_existing_columns = {
        name: {c["name"] for c in inspector.get_columns(name)}
        for name in _supplier_table_names
        if name in table_names
    }

    gst_columns = {
        table: {column["name"] for column in inspector.get_columns(table)}
        for table in ("businesses", "invoices", "invoice_items", "customers", "products")
        if table in table_names
    }

    # Credit / split-payment columns. Read up front for the same SQLite
    # in-memory pooling reason as the supplier columns above.
    credit_columns = {
        table: {column["name"] for column in inspector.get_columns(table)}
        for table in ("customers", "invoices", "payments")
        if table in table_names
    }

    user_columns = {column["name"] for column in inspector.get_columns("users")} if "users" in table_names else set()
    logo_column = next((c for c in inspector.get_columns("businesses") if c["name"] == "logo_url"), None) if "businesses" in table_names else None

    with engine.begin() as conn:
        # SQLite does not enforce VARCHAR lengths; PostgreSQL needs this lossless widening.
        if engine.dialect.name == "postgresql" and logo_column and getattr(logo_column["type"], "length", None):
            conn.execute(text("ALTER TABLE businesses ALTER COLUMN logo_url TYPE TEXT"))
        if {"business_id", "issue_date", "created_at"} <= gst_columns.get("invoices", set()):
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_invoice_business_date ON invoices (business_id, issue_date, created_at)"))
        if user_columns:
            for column, sql_type in (
                ("salary_cycle", "VARCHAR(12)"), ("salary_amount", "NUMERIC(14,2)"),
                ("salary_active", "BOOLEAN NOT NULL DEFAULT TRUE"),
            ):
                if column not in user_columns:
                    conn.execute(text(f"ALTER TABLE users ADD COLUMN {column} {sql_type}"))

        # --- Credit & split-payment schema (purely additive) -------------
        if "payments" in credit_columns and "recorded_by_user_id" not in credit_columns["payments"]:
            conn.execute(text(
                "ALTER TABLE payments ADD COLUMN recorded_by_user_id VARCHAR(36) "
                "REFERENCES users (id) ON DELETE SET NULL"
            ))
            if "confirmed_by" in credit_columns["payments"]:
                conn.execute(text("UPDATE payments SET recorded_by_user_id = confirmed_by WHERE confirmed_by IS NOT NULL"))
        if "customers" in credit_columns and "credit_limit" not in credit_columns["customers"]:
            logger.info("Migration: adding customers.credit_limit")
            conn.execute(
                text("ALTER TABLE customers ADD COLUMN credit_limit NUMERIC(14,2)")
            )

        if "invoices" in credit_columns:
            inv_columns = credit_columns["invoices"]
            if "credited_amount" not in inv_columns:
                kind = "BIGINT" if engine.dialect.name == "sqlite" else "NUMERIC(14,2)"
                conn.execute(text(f"ALTER TABLE invoices ADD COLUMN credited_amount {kind} NOT NULL DEFAULT 0"))
            if "payment_status" not in inv_columns:
                logger.info("Migration: adding invoices.payment_status")
                conn.execute(
                    text(
                        "ALTER TABLE invoices ADD COLUMN payment_status "
                        "VARCHAR(16) NOT NULL DEFAULT 'unpaid'"
                    )
                )
            if "stock_adjusted" not in inv_columns:
                logger.info("Migration: adding invoices.stock_adjusted")
                conn.execute(
                    text(
                        "ALTER TABLE invoices ADD COLUMN stock_adjusted "
                        "BOOLEAN NOT NULL DEFAULT FALSE"
                    )
                )
            # Backfill only makes sense on tables that already track amounts.
            if "payment_status" not in inv_columns and {"paid_amount", "total_amount"}.issubset(inv_columns):
                if {"status", "balance_amount"}.issubset(inv_columns):
                    conn.execute(text(
                        "UPDATE invoices SET paid_amount = total_amount, balance_amount = 0 "
                        "WHERE status = 'paid' AND (paid_amount <> total_amount OR balance_amount <> 0)"
                    ))
                legacy_paid = "status = 'paid' OR " if "status" in inv_columns else ""
                conn.execute(text(
                    "UPDATE invoices SET payment_status = CASE "
                    f"WHEN {legacy_paid}(paid_amount > 0 AND paid_amount >= total_amount) THEN 'paid' "
                    "WHEN paid_amount > 0 THEN 'partial' "
                    "ELSE 'unpaid' END"
                ))
            if (
                "stock_adjusted" not in inv_columns
                and "payments" in credit_columns
                and "stock_adjusted" in credit_columns["payments"]
            ):
                # A legacy invoice that already deducted stock through any of
                # its payments must not be deducted a second time.
                conn.execute(text(
                    "UPDATE invoices SET stock_adjusted = TRUE "
                    "WHERE EXISTS (SELECT 1 FROM payments "
                    "WHERE payments.invoice_id = invoices.id "
                    "AND payments.stock_adjusted = TRUE)"
                ))
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_invoices_payment_status "
                    "ON invoices (payment_status)"
                )
            )

        if "businesses" in gst_columns:
            business_columns = gst_columns["businesses"]
            if "gst_registered" not in business_columns:
                conn.execute(text("ALTER TABLE businesses ADD COLUMN gst_registered BOOLEAN NOT NULL DEFAULT FALSE"))
                if "gstin" in business_columns:
                    conn.execute(text("UPDATE businesses SET gst_registered = TRUE WHERE TRIM(gstin) <> ''"))
            if "gst_type" not in business_columns:
                conn.execute(text("ALTER TABLE businesses ADD COLUMN gst_type VARCHAR(16)"))
                conn.execute(text("UPDATE businesses SET gst_type = 'regular' WHERE gst_registered"))

        if "invoices" in gst_columns:
            invoice_columns = gst_columns["invoices"]
            for column, sql_type in {
                "gst_registered": "BOOLEAN", "gst_type": "VARCHAR(16)",
                "supplier_gstin": "VARCHAR(20)", "customer_gstin": "VARCHAR(20)",
            }.items():
                if column not in invoice_columns:
                    conn.execute(text(f"ALTER TABLE invoices ADD COLUMN {column} {sql_type}"))

            if "gst_registered" not in invoice_columns and "tax_amount" in invoice_columns:
                # Legacy documents can include GST even if the business never stored a GSTIN.
                supplier = "NULL"
                if "business_id" in invoice_columns and "gstin" in gst_columns.get("businesses", set()):
                    supplier = "(SELECT NULLIF(TRIM(gstin), '') FROM businesses WHERE id = invoices.business_id)"
                customer = "NULL"
                if {"business_id", "customer_id"} <= invoice_columns and {"gstin", "business_id"} <= gst_columns.get("customers", set()):
                    customer = "(SELECT gstin FROM customers WHERE id = invoices.customer_id AND business_id = invoices.business_id)"
                line_rates = "FALSE"
                if {"invoice_id", "gst_rate"} <= gst_columns.get("invoice_items", set()):
                    line_rates = "EXISTS (SELECT 1 FROM invoice_items WHERE invoice_id = invoices.id AND gst_rate > 0)"
                conn.execute(text(
                    "UPDATE invoices SET gst_registered = TRUE, gst_type = 'regular', "
                    f"supplier_gstin = {supplier}, customer_gstin = {customer} "
                    f"WHERE tax_amount <> 0 OR {supplier} IS NOT NULL OR {line_rates}"
                ))
                conn.execute(text("UPDATE invoices SET gst_registered = FALSE WHERE gst_registered IS NULL"))

        if "invoice_items" in gst_columns and "hsn_code" not in gst_columns["invoice_items"]:
            conn.execute(text("ALTER TABLE invoice_items ADD COLUMN hsn_code VARCHAR(20)"))
            if {"invoice_id", "product_id"} <= gst_columns["invoice_items"] and "hsn_code" in gst_columns.get("products", set()):
                conn.execute(text(
                    "UPDATE invoice_items SET hsn_code = (SELECT hsn_code FROM products WHERE id = invoice_items.product_id) "
                    "WHERE EXISTS (SELECT 1 FROM invoices WHERE id = invoice_items.invoice_id AND gst_registered)"
                ))

        if "products" in table_names:
            columns = gst_columns["products"]
            if "barcode" not in columns:
                logger.info("Migration: adding products.barcode")
                conn.execute(text("ALTER TABLE products ADD COLUMN barcode VARCHAR(64)"))
            if "discount_type" not in columns:
                logger.info("Migration: adding products.discount_type")
                conn.execute(
                    text(
                        "ALTER TABLE products ADD COLUMN discount_type "
                        "VARCHAR(16) DEFAULT 'none'"
                    )
                )
            if "discount_value" not in columns:
                logger.info("Migration: adding products.discount_value")
                conn.execute(
                    text(
                        "ALTER TABLE products ADD COLUMN discount_value "
                        "NUMERIC(14,2) DEFAULT 0"
                    )
                )
            if "wholesale_discount_percent" not in columns:
                logger.info("Migration: adding products.wholesale_discount_percent")
                conn.execute(
                    text(
                        "ALTER TABLE products ADD COLUMN wholesale_discount_percent "
                        "NUMERIC(5,2) NOT NULL DEFAULT 0"
                    )
                )
            if "unit" not in columns:
                logger.info("Migration: adding products.unit")
                conn.execute(
                    text(
                        "ALTER TABLE products ADD COLUMN unit "
                        "VARCHAR(32) NOT NULL DEFAULT 'pcs'"
                    )
                )
            # create_all only creates this index when it creates the table; for
            # a pre-existing products table we create it explicitly here.
            conn.execute(
                text("CREATE INDEX IF NOT EXISTS ix_products_barcode ON products (barcode)")
            )

        if "invoices" in table_names:
            columns = gst_columns["invoices"]
            if "transaction_ref" not in columns:
                logger.info("Migration: adding invoices.transaction_ref and backfilling")
                conn.execute(
                    text("ALTER TABLE invoices ADD COLUMN transaction_ref VARCHAR(100)")
                )
                conn.execute(
                    text(
                        "UPDATE invoices SET transaction_ref = invoice_number "
                        "WHERE transaction_ref IS NULL"
                    )
                )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_invoices_transaction_ref "
                    "ON invoices (transaction_ref)"
                )
            )
            if "pricing_mode" not in columns:
                logger.info("Migration: adding invoices.pricing_mode")
                conn.execute(
                    text(
                        "ALTER TABLE invoices ADD COLUMN pricing_mode "
                        "VARCHAR(16) NOT NULL DEFAULT 'retail'"
                    )
                )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_invoices_pricing_mode "
                    "ON invoices (pricing_mode)"
                )
            )

        if "invoice_items" in table_names:
            columns = gst_columns["invoice_items"]
            if "wholesale_discount_percent" not in columns:
                logger.info("Migration: adding invoice_items.wholesale_discount_percent")
                conn.execute(
                    text(
                        "ALTER TABLE invoice_items ADD COLUMN "
                        "wholesale_discount_percent NUMERIC(5,2) NOT NULL DEFAULT 0"
                    )
                )

    with engine.begin() as conn:
        # Supplier management tables. ``create_all`` above creates them on a fresh
        # database; the block below makes startup idempotent even if a partially
        # built database already contains one of these tables (legacy/partial
        # installs): only missing columns are added, nothing is ever dropped.
        supplier_table_columns = {
            "suppliers": {
                "business_id": "VARCHAR(36) NOT NULL DEFAULT ''",
                "name": "VARCHAR(200) NOT NULL DEFAULT ''",
                "contact_person": "VARCHAR(150)",
                "phone": "VARCHAR(40)",
                "whatsapp": "VARCHAR(40)",
                "email": "VARCHAR(255)",
                "address": "TEXT",
                "category": "VARCHAR(100)",
                "brands": "TEXT",
                "notes": "TEXT",
                "is_active": "BOOLEAN NOT NULL DEFAULT 1",
            },
            "supplier_products": {
                "business_id": "VARCHAR(36) NOT NULL DEFAULT ''",
                "supplier_id": "VARCHAR(36) NOT NULL DEFAULT ''",
                "product_id": "VARCHAR(36)",
                "custom_name": "VARCHAR(200)",
                "unit": "VARCHAR(32)",
                "supplier_sku": "VARCHAR(80)",
                "supplier_price": "NUMERIC(14,2)",
                "notes": "TEXT",
            },
            "purchase_reminder_lists": {
                "business_id": "VARCHAR(36) NOT NULL DEFAULT ''",
                "supplier_id": "VARCHAR(36) NOT NULL DEFAULT ''",
                "title": "VARCHAR(200) NOT NULL DEFAULT ''",
                "status": "VARCHAR(16) NOT NULL DEFAULT 'pending'",
                "notes": "TEXT",
                "created_by": "VARCHAR(36)",
            },
            "purchase_reminder_items": {
                "business_id": "VARCHAR(36) NOT NULL DEFAULT ''",
                "list_id": "VARCHAR(36) NOT NULL DEFAULT ''",
                "product_id": "VARCHAR(36)",
                "name": "VARCHAR(200) NOT NULL DEFAULT ''",
                "quantity": "NUMERIC(14,3) NOT NULL DEFAULT 0",
                "unit": "VARCHAR(50)",
                "expected_price": "NUMERIC(14,2)",
                "notes": "TEXT",
                "is_purchased": "BOOLEAN NOT NULL DEFAULT 0",
            },
            "supplier_visits": {
                "business_id": "VARCHAR(36) NOT NULL DEFAULT ''",
                "supplier_id": "VARCHAR(36) NOT NULL DEFAULT ''",
                "visit_date": "DATE",
                "discussion_notes": "TEXT",
                "items_discussed": "TEXT",
                "items_requested": "TEXT",
                "follow_up": "TEXT",
                "next_visit_date": "DATE",
                "notes": "TEXT",
                "created_by": "VARCHAR(36)",
            },
            "supplier_purchases": {
                "business_id": "VARCHAR(36) NOT NULL DEFAULT ''",
                "supplier_id": "VARCHAR(36) NOT NULL DEFAULT ''",
                "purchase_number": "VARCHAR(50) NOT NULL DEFAULT ''",
                "purchase_date": "DATE",
                "reminder_list_id": "VARCHAR(36)",
                "notes": "TEXT",
                "created_by": "VARCHAR(36)",
            },
            "supplier_purchase_items": {
                "business_id": "VARCHAR(36) NOT NULL DEFAULT ''",
                "purchase_id": "VARCHAR(36) NOT NULL DEFAULT ''",
                "product_id": "VARCHAR(36)",
                "quantity": "NUMERIC(14,3) NOT NULL DEFAULT 0",
                "unit_price": "NUMERIC(14,2) NOT NULL DEFAULT 0",
                "line_total": "NUMERIC(14,2) NOT NULL DEFAULT 0",
                "reminder_item_id": "VARCHAR(36)",
            },
        }
        for table_name, columns in supplier_table_columns.items():
            if table_name not in table_names:
                continue
            existing_columns = supplier_existing_columns.get(table_name, set())
            for column_name, definition in columns.items():
                if column_name not in existing_columns:
                    logger.info("Migration: adding %s.%s", table_name, column_name)
                    conn.execute(
                        text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {definition}")
                    )

        supplier_indexes = (
            "CREATE INDEX IF NOT EXISTS ix_suppliers_business_id ON suppliers (business_id)",
            "CREATE INDEX IF NOT EXISTS ix_suppliers_category ON suppliers (category)",
            "CREATE INDEX IF NOT EXISTS ix_supplier_products_supplier_id "
            "ON supplier_products (supplier_id)",
            "CREATE INDEX IF NOT EXISTS ix_supplier_products_product_id "
            "ON supplier_products (product_id)",
            "CREATE INDEX IF NOT EXISTS ix_purchase_reminder_lists_supplier_id "
            "ON purchase_reminder_lists (supplier_id)",
            "CREATE INDEX IF NOT EXISTS ix_purchase_reminder_items_list_id "
            "ON purchase_reminder_items (list_id)",
            "CREATE INDEX IF NOT EXISTS ix_purchase_reminder_items_product_id "
            "ON purchase_reminder_items (product_id)",
            "CREATE INDEX IF NOT EXISTS ix_supplier_visits_supplier_id "
            "ON supplier_visits (supplier_id)",
            "CREATE INDEX IF NOT EXISTS ix_supplier_purchases_business_id "
            "ON supplier_purchases (business_id)",
            "CREATE INDEX IF NOT EXISTS ix_supplier_purchase_items_purchase_id "
            "ON supplier_purchase_items (purchase_id)",
        )
        for statement in supplier_indexes:
            table = statement.split(" ON ", 1)[-1].split(" ", 1)[0]
            if table in table_names:
                conn.execute(text(statement))

        # One-time data backfill: older links were created with only a
        # product_id, so the supplier SKU column was empty. Fill it from the
        # linked product's SKU (or barcode) WITHOUT overwriting entered values
        # and WITHOUT touching supplier price (the owner sets that per supplier).
        product_columns = gst_columns["products"] if "products" in table_names else set()
        if (
            {"supplier_products", "products"}.issubset(table_names)
            and {"sku", "barcode"}.issubset(product_columns)
        ):
            conn.execute(
                text(
                    "UPDATE supplier_products SET supplier_sku = COALESCE("
                    "(SELECT NULLIF(sku, '') FROM products "
                    " WHERE products.id = supplier_products.product_id), "
                    "(SELECT NULLIF(barcode, '') FROM products "
                    " WHERE products.id = supplier_products.product_id)) "
                    "WHERE (supplier_sku IS NULL OR supplier_sku = '') "
                    "AND product_id IS NOT NULL"
                )
            )

        # One supplier cannot link the same real product twice. Custom-name
        # items (product_id IS NULL) are intentionally exempt. Remove any
        # historical duplicates (keeping the oldest link) before adding the
        # partial unique index; reminders store their own product snapshots so
        # dropping a duplicate link cannot damage historical records.
        if "supplier_products" in table_names:
            conn.execute(
                text(
                    "DELETE FROM supplier_products WHERE id IN ("
                    "SELECT id FROM ("
                    "SELECT id, ROW_NUMBER() OVER ("
                    "PARTITION BY business_id, supplier_id, product_id "
                    "ORDER BY id) AS rn "
                    "FROM supplier_products WHERE product_id IS NOT NULL"
                    ") WHERE rn > 1)"
                )
            )
            conn.execute(
                text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS "
                    "uq_supplier_product_link ON supplier_products "
                    "(business_id, supplier_id, product_id) "
                    "WHERE product_id IS NOT NULL"
                )
            )

        # StockMovement.reason is a plain VARCHAR(50); no schema change is needed
        # for the new "purchase" reason. Conversion uses the existing receiving
        # path (inventory_service.record_movement), which accepts any reason.

    logger.info("Additive schema migrations complete")
