-- Replaces only the five tables below. Other tables are left alone.
DROP TABLE IF EXISTS past_invoices, goods_receipts, po_lines, purchase_orders, vendors;

CREATE TABLE vendors (
    vendor_id    text PRIMARY KEY,
    name         text NOT NULL,
    tax_id       text NOT NULL UNIQUE,
    bank_account text NOT NULL
);

CREATE TABLE purchase_orders (
    po_id      text PRIMARY KEY,
    vendor_id  text NOT NULL REFERENCES vendors,
    order_date date NOT NULL,
    gst_rate   numeric(4, 2) NOT NULL,
    goods_value numeric(12, 2) NOT NULL  -- sum of the lines, before freight and GST
);

CREATE TABLE po_lines (
    po_id       text NOT NULL REFERENCES purchase_orders,
    line_no     integer NOT NULL,
    description text NOT NULL,
    category    text NOT NULL,
    unit        text NOT NULL,
    quantity    integer NOT NULL CHECK (quantity > 0),
    unit_price  numeric(12, 2) NOT NULL CHECK (unit_price > 0),
    PRIMARY KEY (po_id, line_no)
);

-- One order line can arrive in several deliveries.
CREATE TABLE goods_receipts (
    receipt_id    text NOT NULL,
    po_id         text NOT NULL,
    line_no       integer NOT NULL,
    quantity      integer NOT NULL CHECK (quantity > 0),
    received_date date NOT NULL,
    PRIMARY KEY (receipt_id, line_no),
    FOREIGN KEY (po_id, line_no) REFERENCES po_lines
);

CREATE TABLE past_invoices (
    vendor_id      text NOT NULL REFERENCES vendors,
    invoice_number text NOT NULL,
    invoice_date   date NOT NULL,
    po_id          text NOT NULL REFERENCES purchase_orders,
    total          numeric(12, 2) NOT NULL,
    PRIMARY KEY (vendor_id, invoice_number)
);
