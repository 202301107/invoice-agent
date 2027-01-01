"""Makes the fake company's records: vendors, orders, deliveries and past invoices."""

import random
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

PAISA = Decimal("0.01")
ORDER_GAP = Decimal("0.15")  # one vendor's orders differ by at least this share in value

# (id, name, shortened name, invoice number prefix, separator)
VENDORS = [
    ("V-01", "Drenmark Electricals Private Limited", "Drenmark Elec. Pvt. Ltd.", "DEL", "/"),
    ("V-02", "Aurivelle Chemicals Private Limited", "Aurivelle Chem. Pvt. Ltd.", "AC", "-"),
    ("V-03", "Nimbora Packaging Private Limited", "Nimbora Pkg. Pvt. Ltd.", "NPK", "-"),
    ("V-04", "Jastora Tools and Hardware", "Jastora Tools & Hdwe.", "JTH", "/"),
    ("V-05", "Quillora Stationery Mart", "Quillora Stny. Mart", "QS", "-"),
    ("V-06", "Pelluna Textiles LLP", "Pelluna Tex. LLP", "PT", "/"),
    ("V-07", "Ferrona Steelworks Private Limited", "Ferrona Steelwks. Pvt. Ltd.", "FSW", "-"),
    ("V-08", "Ombrixa Computers Private Limited", "Ombrixa Comp. Pvt. Ltd.", "OCP", "-"),
    ("V-09", "Vantrell Furniture Works", "Vantrell Furn. Wks.", "VFW", "/"),
    ("V-10", "Cindral Paints and Coatings", "Cindral Paints & Ctgs.", "CPC", "-"),
    ("V-11", "Kestrava Timber Company", "Kestrava Timber Co.", "KTC", "/"),
    ("V-12", "Yovanta Plumbing Stores", "Yovanta Plumb. Strs.", "YPS", "-"),
]

# These never appear in our records.
UNKNOWN_VENDORS = {
    "dev": [("Brelmont Glass Traders", "Brelmont Glass Trdrs.", "BGT")],
    "test": [
        ("Zephora Office Interiors", "Zephora Off. Interiors", "ZOI"),
        ("Hulvane Rubber Products", "Hulvane Rubber Prod.", "HRP"),
    ],
}

# vendor: (description, category, unit, price, two other ways a vendor might write it)
# Prices are multiples of Rs 10, so a change of 0.1% is always a whole number of paise.
ITEMS = {
    "V-01": [
        (
            "LED panel light 18W",
            "electrical",
            "nos",
            540,
            "18W LED panel light",
            "LED pnl light 18 W",
        ),
        (
            "LED panel light 36W",
            "electrical",
            "nos",
            980,
            "36W LED panel light",
            "LED pnl light 36 W",
        ),
        (
            "Copper cable 2.5 sqmm",
            "electrical",
            "roll",
            2340,
            "2.5 sqmm copper cable",
            "Cu cable 2.5 sqmm",
        ),
        (
            "Copper cable 4 sqmm",
            "electrical",
            "roll",
            3680,
            "4 sqmm copper cable",
            "Cu cable 4 sqmm",
        ),
        ("MCB switch 32A", "electrical", "nos", 310, "32A MCB switch", "MCB sw. 32 A"),
    ],
    "V-02": [
        ("Floor cleaner 5L", "chemical", "can", 420, "5L floor cleaner", "Floor clnr 5 L"),
        ("Hand sanitiser 5L", "chemical", "can", 690, "5L hand sanitiser", "Hand sntzr 5 L"),
        ("Machine oil 20L", "chemical", "drum", 4350, "20L machine oil", "Mach. oil 20 L"),
        ("Degreaser 10L", "chemical", "can", 1760, "10L degreaser", "Degrsr 10 L"),
        ("Distilled water 20L", "chemical", "can", 260, "20L distilled water", "Dist. water 20 L"),
    ],
    "V-03": [
        ("Carton box 12x10x8", "packaging", "nos", 40, "12x10x8 carton box", "Ctn box 12x10x8"),
        ("Carton box 18x12x12", "packaging", "nos", 70, "18x12x12 carton box", "Ctn box 18x12x12"),
        (
            "Bubble wrap roll 50m",
            "packaging",
            "roll",
            850,
            "50m bubble wrap roll",
            "Bubble wrp 50 m",
        ),
        ("Packing tape 48mm", "packaging", "roll", 60, "48mm packing tape", "Pkg tape 48 mm"),
        ("Stretch film 500mm", "packaging", "roll", 640, "500mm stretch film", "Strch film 500 mm"),
    ],
    "V-04": [
        ("Drill bit set 13pc", "tools", "set", 1240, "13pc drill bit set", "Drill bit st 13 pc"),
        ("Hex bolt M10", "tools", "box", 380, "M10 hex bolt", "Hex blt M10"),
        ("Hex bolt M12", "tools", "box", 470, "M12 hex bolt", "Hex blt M12"),
        ("Angle grinder 100mm", "tools", "nos", 3150, "100mm angle grinder", "Angle grndr 100 mm"),
        ("Measuring tape 5m", "tools", "nos", 190, "5m measuring tape", "Meas. tape 5 m"),
    ],
    "V-05": [
        ("A4 paper ream", "stationery", "ream", 280, "Ream A4 paper", "A4 ppr ream"),
        ("Ballpoint pen blue", "stationery", "box", 120, "Blue ballpoint pen", "Ballpt pen blue"),
        (
            "Ballpoint pen black",
            "stationery",
            "box",
            130,
            "Black ballpoint pen",
            "Ballpt pen black",
        ),
        ("Box file large", "stationery", "nos", 160, "Large box file", "Box file lge"),
        ("Whiteboard marker", "stationery", "box", 240, "Marker whiteboard", "Whitebrd marker"),
    ],
    "V-06": [
        (
            "Cotton uniform shirt",
            "textile",
            "nos",
            560,
            "Uniform shirt cotton",
            "Cttn uniform shirt",
        ),
        (
            "Cotton uniform trouser",
            "textile",
            "nos",
            720,
            "Uniform trouser cotton",
            "Cttn uniform trouser",
        ),
        (
            "Microfibre cloth pack",
            "textile",
            "pack",
            230,
            "Pack microfibre cloth",
            "Microfbr cloth pack",
        ),
        ("Canvas apron", "textile", "nos", 340, "Apron canvas", "Canvs apron"),
        ("Towel roll", "textile", "roll", 410, "Roll towel", "Twl roll"),
    ],
    "V-07": [
        ("Steel rod 12mm", "steel", "nos", 450, "12mm steel rod", "Stl rod 12 mm"),
        ("Steel rod 16mm", "steel", "nos", 780, "16mm steel rod", "Stl rod 16 mm"),
        ("Steel sheet 2mm", "steel", "nos", 2150, "2mm steel sheet", "Stl sheet 2 mm"),
        ("Steel angle 40mm", "steel", "nos", 960, "40mm steel angle", "Stl angle 40 mm"),
        ("Safety helmet", "safety", "nos", 320, "Helmet safety", "Safety hlmt"),
        ("Work gloves", "safety", "pair", 90, "Gloves work", "Wrk gloves"),
    ],
    "V-08": [
        ("Laptop stand", "computer", "nos", 1290, "Stand laptop", "Laptop stnd"),
        ("USB keyboard", "computer", "nos", 650, "Keyboard USB", "USB keybrd"),
        ("USB mouse", "computer", "nos", 380, "Mouse USB", "USB mse"),
        ("LED monitor 24in", "computer", "nos", 9400, "24in LED monitor", "LED mntr 24 in"),
        ("HDMI cable 2m", "computer", "nos", 270, "2m HDMI cable", "HDMI cbl 2 m"),
    ],
    "V-09": [
        ("Office chair mesh", "furniture", "nos", 4650, "Mesh office chair", "Off. chair mesh"),
        ("Office desk 4ft", "furniture", "nos", 7800, "4ft office desk", "Off. desk 4 ft"),
        (
            "Filing cabinet 3 drawer",
            "furniture",
            "nos",
            8900,
            "3 drawer filing cabinet",
            "Filing cab. 3 drawer",
        ),
        ("Visitor chair", "furniture", "nos", 2350, "Chair visitor", "Visitor chr"),
        ("Book shelf 5ft", "furniture", "nos", 5150, "5ft book shelf", "Book shlf 5 ft"),
    ],
    "V-10": [
        (
            "Wall paint white 20L",
            "paint",
            "bucket",
            3900,
            "White wall paint 20L",
            "Wall pnt white 20 L",
        ),
        (
            "Wall paint grey 20L",
            "paint",
            "bucket",
            4050,
            "Grey wall paint 20L",
            "Wall pnt grey 20 L",
        ),
        ("Primer 10L", "paint", "bucket", 1650, "10L primer", "Prmr 10 L"),
        ("Paint roller 9in", "paint", "nos", 210, "9in paint roller", "Paint rllr 9 in"),
        ("Thinner 5L", "paint", "can", 730, "5L thinner", "Thnr 5 L"),
    ],
    "V-11": [
        ("Plywood sheet 12mm", "timber", "nos", 1480, "12mm plywood sheet", "Plywd sheet 12 mm"),
        ("Plywood sheet 18mm", "timber", "nos", 2060, "18mm plywood sheet", "Plywd sheet 18 mm"),
        ("Pine plank 6ft", "timber", "nos", 390, "6ft pine plank", "Pine plnk 6 ft"),
        ("Teak beam 8ft", "timber", "nos", 5400, "8ft teak beam", "Teak bm 8 ft"),
        ("Timber pallet", "timber", "nos", 1150, "Pallet timber", "Tmbr pallet"),
    ],
    "V-12": [
        ("PVC pipe 25mm", "plumbing", "nos", 260, "25mm PVC pipe", "PVC pp 25 mm"),
        ("PVC pipe 40mm", "plumbing", "nos", 430, "40mm PVC pipe", "PVC pp 40 mm"),
        ("Brass valve 25mm", "plumbing", "nos", 890, "25mm brass valve", "Brs valve 25 mm"),
        ("PVC elbow 25mm", "plumbing", "nos", 30, "25mm PVC elbow", "PVC elbw 25 mm"),
        ("Water tank 500L", "plumbing", "nos", 4700, "500L water tank", "Wtr tank 500 L"),
    ],
}
ALIASES = {item[0]: item[4:] for items in ITEMS.values() for item in items}


def money(value) -> Decimal:
    return Decimal(value).quantize(PAISA, ROUND_HALF_UP)


def add_gst(goods: Decimal, freight: Decimal, rate: Decimal) -> tuple[Decimal, Decimal]:
    """Return the GST and the total."""
    gst = money((goods + freight) * rate / 100)
    return gst, goods + freight + gst


class World:
    def __init__(self, rng: random.Random) -> None:
        self.rng = rng
        self.po_numbers = rng.sample(range(4100, 9900), 400)
        self.receipt_numbers = rng.sample(range(10000, 99999), 900)
        self.unused_ids = rng.sample(range(1000, 9999), 60)  # for tax numbers
        self.goods_values: dict[str, list[Decimal]] = {v[0]: [] for v in VENDORS}
        self.next_invoice = {v[3]: rng.randint(1100, 4000) for v in VENDORS}
        self.vendors = {}
        for vendor_id, name, *_ in VENDORS:
            self.vendors[vendor_id] = {
                "vendor_id": vendor_id,
                "name": name,
                "tax_id": self.new_tax_id(),
                "bank_account": self.new_bank_account(),
            }
        self.orders: list[dict] = []
        self.order_lines: list[dict] = []
        self.receipts: list[dict] = []
        self.past_invoices: list[dict] = []

    def new_tax_id(self) -> str:
        return f"FAKE-GSTIN-{self.unused_ids.pop()}"

    def new_bank_account(self) -> str:
        return f"TEST-ACCT-{self.rng.randint(10_000_000, 99_999_999)}"

    def new_invoice_number(self, vendor_id: str) -> str:
        prefix, separator = next(v[3:] for v in VENDORS if v[0] == vendor_id)
        self.next_invoice[prefix] += self.rng.randint(13, 60)
        return f"{prefix}{separator}{self.next_invoice[prefix]}"

    def new_lines(self, vendor_id: str, category: str | None = None) -> list[dict]:
        """Pick items and quantities whose value is clearly different from the vendor's others."""
        rng = self.rng
        for _ in range(5000):
            items = rng.sample(ITEMS[vendor_id], rng.randint(2, 4))
            if category and category not in [item[1] for item in items]:
                continue
            size = rng.choice([1, 1, 2, 5, 10])
            lines = [
                {
                    "line_no": number,
                    "description": description,
                    "category": item_category,
                    "unit": unit,
                    "quantity": rng.randint(5, 60) * size,
                    "unit_price": money(price),
                }
                for number, (description, item_category, unit, price, *_) in enumerate(items, 1)
            ]
            value = goods_value(lines)
            others = self.goods_values[vendor_id]
            if 4_000 <= value <= 2_500_000 and all(
                abs(value - other) >= ORDER_GAP * max(value, other) for other in others
            ):
                others.append(value)
                return lines
        raise RuntimeError(f"No room for another distinct order from {vendor_id}")

    def add_order(
        self,
        vendor_id: str,
        lines: list[dict],
        ordered: date,
        received: dict[int, int] | None = None,
    ) -> tuple[dict, date]:
        """Record an order and its deliveries. Returns the order and the last delivery date.

        `received` gives the quantity that arrived for a line, when it is not all of it.
        """
        rng = self.rng
        order = {
            "po_id": f"PO-{self.po_numbers.pop()}",
            "vendor_id": vendor_id,
            "order_date": ordered,
            "gst_rate": Decimal(rng.choice(["5.00", "18.00"])),
            "goods_value": goods_value(lines),
        }
        self.orders.append(order)
        self.order_lines += [{"po_id": order["po_id"], **line} for line in lines]

        arrived = {line["line_no"]: line["quantity"] for line in lines} | (received or {})
        first_day = ordered + timedelta(days=rng.randint(4, 12))
        second_day = first_day + timedelta(days=rng.randint(2, 7))
        deliveries = {first_day: dict(arrived)}
        if rng.random() < 0.4:  # split into two deliveries
            part = {line_no: quantity // 2 for line_no, quantity in arrived.items()}
            deliveries = {
                first_day: part,
                second_day: {n: quantity - part[n] for n, quantity in arrived.items()},
            }
        for day, quantities in deliveries.items():
            receipt_id = f"GR-{self.receipt_numbers.pop()}"
            self.receipts += [
                {
                    "receipt_id": receipt_id,
                    "po_id": order["po_id"],
                    "line_no": line_no,
                    "quantity": quantity,
                    "received_date": day,
                }
                for line_no, quantity in quantities.items()
                if quantity > 0
            ]
        return order, max(deliveries)

    def add_past_invoice(self, order: dict, number: str, day: date, total: Decimal) -> None:
        self.past_invoices.append(
            {
                "vendor_id": order["vendor_id"],
                "invoice_number": number,
                "invoice_date": day,
                "po_id": order["po_id"],
                "total": total,
            }
        )

    def random_order_date(self) -> date:
        return date(2026, 8, 1) + timedelta(days=self.rng.randint(0, 80))

    def add_background_orders(self) -> None:
        """Ordinary history, so that an order in the database does not point to a test case."""
        for vendor_id in self.vendors:
            for kind in ["paid", "paid", "open", "part delivered"]:
                lines = self.new_lines(vendor_id)
                received = {1: lines[0]["quantity"] * 2 // 3} if kind == "part delivered" else None
                order, arrived = self.add_order(
                    vendor_id, lines, self.random_order_date(), received
                )
                if kind == "paid":
                    _, total = add_gst(order["goods_value"], Decimal(0), order["gst_rate"])
                    day = arrived + timedelta(days=self.rng.randint(1, 6))
                    self.add_past_invoice(order, self.new_invoice_number(vendor_id), day, total)

    def records(self) -> dict[str, list[dict]]:
        """The five tables. Sorted by random IDs, so the order says nothing about the cases."""
        return {
            "vendors": list(self.vendors.values()),
            "purchase_orders": sorted(self.orders, key=lambda r: r["po_id"]),
            "po_lines": sorted(self.order_lines, key=lambda r: (r["po_id"], r["line_no"])),
            "goods_receipts": sorted(self.receipts, key=lambda r: (r["receipt_id"], r["line_no"])),
            "past_invoices": sorted(
                self.past_invoices, key=lambda r: (r["vendor_id"], r["invoice_number"])
            ),
        }


def goods_value(lines: list[dict]) -> Decimal:
    return sum((line["quantity"] * line["unit_price"] for line in lines), Decimal("0.00"))
