#!/usr/bin/env python3
"""
generate_messy_data.py
======================
Generates a NEW random, deliberately messy business dataset on every run.
Standard library only (Python 3.8+). No pip installs needed.

Domains:  taxi | ecommerce | oil_gas | shipping | streaming

Usage:
    python generate_messy_data.py                      # all domains, random size and messiness
    python generate_messy_data.py --domains taxi shipping
    python generate_messy_data.py --rows 20000 --mess 0.8
    python generate_messy_data.py --seed 42            # reproducible (same day)
    python generate_messy_data.py --mess 0             # clean data, useful as a baseline

Output:
    data/bronze/<domain>/*.csv | *.jsonl   (existing files in each generated domain folder are replaced)
    data/bronze/manifest.json              <- the "answer key": which issues were injected
"""
import argparse
import csv
import json
import math
import random
import shutil
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from itertools import accumulate
from pathlib import Path

# ----------------------------------------------------------------------------
# Constants
# ----------------------------------------------------------------------------
NULL_TOKENS = ["", "N/A", "NA", "null", "NULL", "None", "-", "nan", "?", "n/a"]
DATETIME_FMTS = ["%d/%m/%Y %H:%M", "%m/%d/%Y %I:%M %p", "%Y/%m/%d %H:%M:%S",
                 "%d-%b-%Y %H:%M:%S", "%Y%m%d %H%M%S"]
DATE_FMTS = ["%d/%m/%Y", "%m-%d-%Y", "%Y/%m/%d", "%d %b %Y", "%B %d, %Y"]
FIRST = ["Liam", "Olivia", "Noah", "Emma", "Aarav", "Sofia", "Mateo", "Yuki", "Fatima", "Lucas",
         "Priya", "Chen", "Amara", "Hugo", "Zoe", "Omar", "Ines", "Kenji", "Nora", "Diego"]
LAST = ["Smith", "Garcia", "Patel", "Kim", "Nguyen", "Silva", "Mueller", "Rossi", "Khan", "Brown",
        "Sato", "Ivanov", "Okafor", "Martin", "Haddad", "Larsen", "Lopez", "Chen", "Dubois", "Singh"]
EMAIL_DOMAINS = ["gmail.com", "yahoo.com", "outlook.com", "proton.me", "icloud.com", "company.io"]
PREFIXES = ["Northwind", "Apex", "BlueRiver", "Summit", "Ironclad", "Zenith", "Harbor", "Vertex",
            "Crestline", "Redwood", "Atlas", "Nimbus", "Pioneer", "Orion", "Falcon"]
SUFFIXES = {"taxi": ["Cabs", "Rides", "Mobility"], "ecommerce": ["Mart", "Shop", "Direct"],
            "oil_gas": ["Energy", "Petroleum", "Resources"], "shipping": ["Maritime", "Lines", "Logistics"],
            "streaming": ["Stream", "Play", "Flix"]}


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


def person(rng):
    return f"{rng.choice(FIRST)} {rng.choice(LAST)}"


class TimeSampler:
    """Draws random timestamps with hour-of-day and day-of-range weighting (realistic peaks)."""

    def __init__(self, rng, start, end, hour_w, day_w=lambda d: 1.0):
        self.rng = rng
        self.days = [start + timedelta(days=i) for i in range(max(1, (end - start).days))]
        self.cw = list(accumulate(day_w(d) for d in self.days))
        self.hcw = list(accumulate(hour_w))

    def __call__(self):
        d = self.rng.choices(self.days, cum_weights=self.cw)[0]
        h = self.rng.choices(range(24), cum_weights=self.hcw)[0]
        return d.replace(hour=h, minute=self.rng.randrange(60), second=self.rng.randrange(60))


# ----------------------------------------------------------------------------
# The mess engine
# ----------------------------------------------------------------------------
class Messifier:
    """Injects realistic data quality problems and counts each kind (for the manifest)."""

    def __init__(self, rng, level):
        self.rng, self.level, self.issues = rng, level, Counter()

    def hit(self, p, issue):
        if self.rng.random() < p * self.level:
            self.issues[issue] += 1
            return True
        return False

    def typo(self, s):
        if len(s) < 4:
            return s
        i = self.rng.randrange(1, len(s) - 1)
        op = self.rng.choice(["drop", "swap", "dup"])
        if op == "drop":
            return s[:i] + s[i + 1:]
        if op == "swap":
            return s[:i] + s[i + 1] + s[i] + s[i + 2:]
        return s[:i] + s[i] + s[i:]

    def cell(self, v, kind):
        rng = self.rng
        if kind in ("id", "raw") or v is None:
            return v
        if self.hit(0.035, "missing_values"):
            return rng.choice(NULL_TOKENS)

        if kind == "text":
            return f"{v} " if self.hit(0.05, "trailing_whitespace") else v
        if kind == "email":
            if self.hit(0.05, "invalid_emails"):
                return rng.choice([v.replace("@", " at "), v.replace("@", ""), v.split("@")[0],
                                   v.replace(".com", ",com")])
            return v.upper() if self.hit(0.05, "inconsistent_casing_whitespace") else v
        if kind == "bool":
            pairs = [("true", "false"), ("Y", "N"), ("yes", "no"), (1, 0), ("T", "F")]
            if self.hit(0.35, "mixed_boolean_encodings"):
                t, f = rng.choice(pairs)
            else:
                t, f = "true", "false"
            return t if v else f
        if kind == "cat":
            if self.hit(0.07, "inconsistent_casing_whitespace"):
                return rng.choice([v.upper(), v.lower(), f" {v}", f"{v} ", v.title()])
            if self.hit(0.025, "typos_in_categories"):
                return self.typo(str(v))
            return v
        if kind == "int":
            if self.hit(0.01, "invalid_counts_negative_zero_999"):
                return rng.choice([-1, 0, -5, 999])
            return int(v)
        if kind in ("num", "money"):
            if self.hit(0.012, "outliers"):
                v = v * rng.choice([10, 100, 1000, -1])
            if kind == "money" and self.hit(0.05, "numbers_as_formatted_strings"):
                return rng.choice([f"${v:,.2f}", f"{v:,.2f}", f"{v:.2f} USD", f"{v:.2f}".replace(".", ",")])
            if kind == "num" and self.hit(0.04, "decimal_comma_strings"):
                return f"{v:.2f}".replace(".", ",")
            return round(v, 2)
        if kind == "geo":
            if self.hit(0.01, "invalid_coordinates"):
                return rng.choice([0.0, 999.0, -999.0])
            return round(v, 5)
        if kind in ("date", "datetime", "ts_any"):
            iso = {"date": "%Y-%m-%d", "datetime": "%Y-%m-%d %H:%M:%S", "ts_any": "%Y-%m-%dT%H:%M:%SZ"}[kind]
            if self.hit(0.02, "placeholder_dates"):
                return rng.choice(["0000-00-00", "1970-01-01", "9999-12-31", "01/01/1900"])
            if kind == "ts_any" and self.hit(0.15, "epoch_timestamps"):
                return int(v.timestamp() * 1000)
            if self.hit(0.25, "mixed_date_formats"):
                return v.strftime(rng.choice(DATE_FMTS if kind == "date" else DATETIME_FMTS))
            return v.strftime(iso)
        return v

    def table(self, rows, kinds):
        out = []
        for r in rows:
            clean = {c: self.cell(v, kinds.get(c, "raw")) for c, v in r.items()}
            out.append(clean)
            if self.hit(0.03, "duplicate_rows"):
                out.append(dict(clean))
        if self.hit(0.8, "unordered_rows"):
            self.rng.shuffle(out)
        return out


@dataclass
class Ctx:
    rng: random.Random
    m: Messifier
    rows: int
    start: datetime
    end: datetime
    dir: Path
    files: list = field(default_factory=list)


def rename(col, style):
    parts = col.split("_")
    if style == "title":
        return " ".join(p.capitalize() for p in parts)
    if style == "upper":
        return col.upper()
    if style == "camel":
        return parts[0] + "".join(p.capitalize() for p in parts[1:])
    return col


def write_table(c, name, rows, kinds):
    """Write a CSV table (possibly split into parts with drifting headers/delimiters)."""
    m, rng = c.m, c.rng
    data = m.table(rows, kinds)
    cols = list(rows[0].keys())
    n_parts = 1 if len(data) < 400 else rng.choice([1, 2, 3])
    chunk = math.ceil(len(data) / n_parts)
    for p in range(n_parts):
        part = data[p * chunk:(p + 1) * chunk]
        style = "snake"
        if p > 0 and m.hit(0.8, "header_style_drift_across_files"):
            style = rng.choice(["title", "upper", "camel"])
        delim = rng.choice([";", "|", "\t"]) if m.hit(0.15, "mixed_delimiters") else ","
        fname = f"{name}.csv" if n_parts == 1 else f"{name}_part{p + 1}.csv"
        enc = "utf-8-sig" if m.hit(0.1, "utf8_bom") else "utf-8"
        idx_col = m.hit(0.1, "extra_index_column")
        header = [rename(col, style) for col in cols]
        with open(c.dir / fname, "w", newline="", encoding=enc) as f:
            if m.hit(0.15, "junk_preamble_line"):
                f.write("# exported by legacy_system v2.1 - DO NOT EDIT\n")
            w = csv.writer(f, delimiter=delim)
            w.writerow((["Unnamed: 0"] if idx_col else []) + header)
            for i, r in enumerate(part):
                w.writerow(([i] if idx_col else []) + [r[col] for col in cols])
            if m.hit(0.1, "trailing_summary_row"):
                f.write(f"TOTAL ROWS{delim}{len(part)}\n")
        c.files.append({"file": f"{c.dir.name}/{fname}", "rows_written": len(part), "columns": header})


def write_jsonl(c, name, rows, kinds, post=None):
    recs = c.m.table(rows, kinds)
    if post:
        recs = [post(r) for r in recs]
    fname = f"{name}.jsonl"
    with open(c.dir / fname, "w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r, default=str) + "\n")
    c.files.append({"file": f"{c.dir.name}/{fname}", "rows_written": len(recs), "columns": list(rows[0].keys())})


# ----------------------------------------------------------------------------
# Domain: TAXI
# ----------------------------------------------------------------------------
TAXI_ZONES = ["Downtown", "Airport", "Central Station", "Harbor", "Old Town", "University", "Tech Park",
              "Midtown", "Riverside", "Stadium", "Hospital District", "Financial District", "Eastside",
              "Westgate", "Northfield", "Southpoint", "Convention Center", "Lakeshore", "Market Square",
              "Industrial Park", "Hillcrest", "Suburb North", "Suburb South", "Seaport"]
TAXI_HOUR_W = [2, 1, 1, 1, 1, 2, 4, 8, 10, 7, 5, 5, 6, 5, 5, 6, 8, 10, 9, 7, 6, 5, 4, 3]


def gen_taxi(c):
    rng, m = c.rng, c.m
    names = set(rng.sample(TAXI_ZONES, rng.randint(14, len(TAXI_ZONES)))) | {"Airport", "Downtown"}
    zones = {z: (rng.uniform(0, 30), rng.uniform(0, 30)) for z in names}
    zn = list(zones)
    n_drv = max(25, c.rows // 60)
    drivers = [{
        "driver_id": f"D{i:05d}", "driver_name": person(rng),
        "vehicle_type": rng.choices(["sedan", "suv", "van", "ev", "luxury"], [50, 20, 10, 15, 5])[0],
        "license_plate": "".join(rng.choices("ABCDEFGHJKLMNPRSTUVWXYZ", k=3)) + str(rng.randint(100, 999)),
        "hire_date": c.start.date() - timedelta(days=rng.randint(30, 2500)),
        "rating": clamp(rng.gauss(4.7, 0.25), 3.2, 5.0)} for i in range(1, n_drv + 1)]
    dcw = list(accumulate(rng.paretovariate(2) for _ in drivers))
    ts = TimeSampler(rng, c.start, c.end, TAXI_HOUR_W, lambda d: 1.3 if d.weekday() in (4, 5) else 1.0)

    trips = []
    for i in range(1, c.rows + 1):
        pu, do = rng.choice(zn), rng.choice(zn)
        (x1, y1), (x2, y2) = zones[pu], zones[do]
        dist = math.hypot(x1 - x2, y1 - y2) * 1.3 if pu != do else rng.uniform(0.8, 3.0)
        dist = max(dist, 0.6)
        pickup = ts()
        h = pickup.hour
        rush = h in (7, 8, 9, 16, 17, 18, 19)
        speed = (17 if rush else 34) * rng.uniform(0.75, 1.2)
        dur = dist / speed * 60 + rng.uniform(2, 7)
        dropoff = pickup + timedelta(minutes=dur)
        surge = rng.choice([1.0, 1.0, 1.25, 1.5, 2.0]) if rush or h in (22, 23, 0, 1) else 1.0
        pay = rng.choices(["card", "cash", "app_wallet", "voucher"], [55, 25, 17, 3])[0]
        base = (3.0 + 1.6 * dist + 0.4 * dur) * surge
        tip = base * rng.choice([0, 0.1, 0.15, 0.2, 0.25]) if pay in ("card", "app_wallet") else 0.0
        toll = rng.choice([0, 4.5, 7.0]) if "Airport" in (pu, do) else 0.0
        # silent business-logic corruption
        if m.hit(0.03, "mixed_units_km_vs_miles"):
            dist *= 0.621
        if m.hit(0.01, "dropoff_before_pickup"):
            pickup, dropoff = dropoff, pickup
        drv = rng.choices(drivers, cum_weights=dcw)[0]["driver_id"]
        if m.hit(0.015, "orphan_foreign_keys"):
            drv = f"D{rng.randint(90000, 99999)}"
        trips.append({
            "trip_id": f"T{i:07d}", "driver_id": drv, "pickup_ts": pickup, "dropoff_ts": dropoff,
            "pickup_zone": pu, "dropoff_zone": do,
            "passenger_count": rng.choices([1, 2, 3, 4, 5, 6], [62, 20, 7, 6, 3, 2])[0],
            "distance_km": dist, "duration_min": dur, "surge_multiplier": surge,
            "base_fare": base, "tip_amount": tip, "toll_amount": toll,
            "total_amount": base + tip + toll, "payment_type": pay})

    write_table(c, "drivers", drivers, {"driver_id": "id", "driver_name": "text", "vehicle_type": "cat",
                                        "license_plate": "text", "hire_date": "date", "rating": "num"})
    write_table(c, "trips", trips, {
        "trip_id": "id", "driver_id": "id", "pickup_ts": "datetime", "dropoff_ts": "datetime",
        "pickup_zone": "cat", "dropoff_zone": "cat", "passenger_count": "int", "distance_km": "num",
        "duration_min": "num", "surge_multiplier": "num", "base_fare": "money", "tip_amount": "money",
        "toll_amount": "money", "total_amount": "money", "payment_type": "cat"})
    return {"zones": len(zones), "drivers": n_drv}


# ----------------------------------------------------------------------------
# Domain: E-COMMERCE
# ----------------------------------------------------------------------------
PRODUCT_CATS = {"Electronics": (30, 1200, ["Headphones", "Speaker", "Monitor", "Charger", "Camera"]),
                "Home & Kitchen": (8, 300, ["Blender", "Lamp", "Cookware Set", "Vacuum", "Kettle"]),
                "Fashion": (10, 200, ["Jacket", "Sneakers", "Backpack", "Jeans", "Watch"]),
                "Beauty": (5, 80, ["Serum", "Moisturizer", "Perfume", "Lipstick", "Shampoo"]),
                "Sports": (10, 400, ["Yoga Mat", "Dumbbells", "Tent", "Bike Helmet", "Running Belt"]),
                "Books": (5, 40, ["Novel", "Cookbook", "Biography", "Guide", "Atlas"]),
                "Toys": (8, 120, ["Puzzle", "Robot Kit", "Board Game", "Plush", "Building Set"])}
PRODUCT_ADJ = ["Pro", "Classic", "Ultra", "Eco", "Smart", "Mini", "Deluxe", "Essential"]
EC_HOUR_W = [2, 1, 1, 1, 1, 2, 3, 5, 6, 6, 6, 7, 8, 7, 6, 6, 7, 8, 9, 10, 10, 8, 5, 3]


def gen_ecommerce(c):
    rng, m = c.rng, c.m
    countries = ["US", "UK", "DE", "FR", "CA", "AU", "IN", "BR", "ES", "NL"]
    cw = [40, 12, 9, 7, 7, 5, 8, 4, 4, 4]
    n_c = max(60, c.rows // 4)
    customers = []
    for i in range(1, n_c + 1):
        fn, ln = rng.choice(FIRST), rng.choice(LAST)
        customers.append({
            "customer_id": f"C{i:06d}", "first_name": fn, "last_name": ln,
            "email": f"{fn}.{ln}{rng.randint(1, 99)}@{rng.choice(EMAIL_DOMAINS)}".lower(),
            "country": rng.choices(countries, cw)[0],
            "signup_date": c.start.date() - timedelta(days=rng.randint(0, 900)),
            "segment": rng.choices(["new", "regular", "vip"], [40, 48, 12])[0],
            "marketing_opt_in": rng.random() < 0.6})

    products = []
    for i in range(1, rng.randint(40, 150) + 1):
        cat = rng.choice(list(PRODUCT_CATS))
        lo, hi, nouns = PRODUCT_CATS[cat]
        price = round(math.exp(rng.uniform(math.log(lo), math.log(hi))), 2)
        products.append({"sku": f"SKU-{i:05d}", "product_name": f"{rng.choice(PRODUCT_ADJ)} {rng.choice(nouns)}",
                         "category": cat, "unit_price": price, "unit_cost": price * rng.uniform(0.45, 0.8),
                         "stock_qty": rng.randint(0, 800)})
    pcw = list(accumulate(rng.paretovariate(1.2) for _ in products))
    ccw = list(accumulate(rng.paretovariate(1.5) for _ in customers))

    def day_w(d):
        base = 3.0 if (d.month == 11 and d.day >= 20) else 2.0 if (d.month == 12 and d.day <= 24) else 1.0
        return base * (1.1 if d.weekday() >= 5 else 1.0)

    ts = TimeSampler(rng, c.start, c.end, EC_HOUR_W, day_w)
    orders, items = [], []
    for i in range(1, c.rows + 1):
        oid = f"O{i:07d}"
        cust = rng.choices(customers, cum_weights=ccw)[0]["customer_id"]
        if m.hit(0.02, "orphan_foreign_keys"):
            cust = f"C{rng.randint(900000, 999999)}"
        code = rng.choices([None, "SAVE10", "WELCOME15", "BF25", "FREESHIP"], [70, 10, 8, 4, 8])[0]
        disc = {"SAVE10": 0.10, "WELCOME15": 0.15, "BF25": 0.25}.get(code, 0.0)
        subtotal = 0.0
        for ln in range(1, rng.choices([1, 2, 3, 4, 5], [45, 28, 15, 8, 4])[0] + 1):
            p = rng.choices(products, cum_weights=pcw)[0]
            qty = rng.choices([1, 2, 3], [75, 18, 7])[0]
            subtotal += qty * p["unit_price"]
            items.append({"order_id": oid, "line_no": ln, "sku": p["sku"], "quantity": qty,
                          "unit_price": p["unit_price"]})
        ship = 0.0 if (subtotal > 50 or code == "FREESHIP") else rng.choice([4.99, 7.99])
        total = subtotal * (1 - disc) + ship
        if m.hit(0.02, "order_total_mismatch_with_items"):
            total *= rng.uniform(0.8, 1.2)
        orders.append({
            "order_id": oid, "customer_id": cust, "order_ts": ts(),
            "status": rng.choices(["delivered", "shipped", "cancelled", "returned", "pending"], [78, 6, 6, 7, 3])[0],
            "channel": rng.choices(["web", "mobile_app", "marketplace"], [50, 38, 12])[0],
            "payment_method": rng.choices(["credit_card", "paypal", "apple_pay", "bank_transfer"], [55, 22, 15, 8])[0],
            "shipping_country": rng.choices(countries, cw)[0], "discount_code": code,
            "shipping_fee": ship, "order_total": total, "is_gift": rng.random() < 0.08})

    write_table(c, "customers", customers, {
        "customer_id": "id", "first_name": "text", "last_name": "text", "email": "email", "country": "cat",
        "signup_date": "date", "segment": "cat", "marketing_opt_in": "bool"})
    write_table(c, "products", products, {
        "sku": "id", "product_name": "text", "category": "cat", "unit_price": "money", "unit_cost": "money",
        "stock_qty": "int"})
    write_table(c, "orders", orders, {
        "order_id": "id", "customer_id": "id", "order_ts": "datetime", "status": "cat", "channel": "cat",
        "payment_method": "cat", "shipping_country": "cat", "discount_code": "cat", "shipping_fee": "money",
        "order_total": "money", "is_gift": "bool"})
    write_table(c, "order_items", items, {
        "order_id": "id", "line_no": "raw", "sku": "id", "quantity": "int", "unit_price": "money"})
    return {"customers": n_c, "products": len(products)}


# ----------------------------------------------------------------------------
# Domain: OIL & GAS
# ----------------------------------------------------------------------------
BASINS = {"Permian": (31.9, -102.0), "Bakken": (48.1, -103.0), "Eagle Ford": (28.8, -98.2),
          "North Sea": (58.5, 1.5), "Marcellus": (41.5, -77.0), "Anadarko": (35.5, -98.5)}
OPERATORS = ["Redstone Operating", "Meridian E&P", "Sandhill Resources", "Boreal Energy", "Coastal Drilling Co"]


def gen_oil_gas(c):
    rng, m = c.rng, c.m
    n_w = clamp(c.rows // rng.randint(120, 250), 8, 80)
    days = clamp(c.rows // n_w, 30, max(30, (c.end - c.start).days))
    p_start = c.end - timedelta(days=days)
    chosen = rng.sample(list(BASINS), rng.randint(1, 3))
    wells, params = [], {}
    for i in range(1, n_w + 1):
        b = rng.choice(chosen)
        lat0, lon0 = BASINS[b]
        wid = f"W-{i:04d}"
        wtype = rng.choices(["horizontal", "vertical", "directional"], [70, 20, 10])[0]
        wells.append({
            "well_id": wid, "basin": b, "field": f"{rng.choice(LAST)} Field", "operator": rng.choice(OPERATORS),
            "well_type": wtype, "lateral_length_ft": rng.randint(4000, 12000) if wtype == "horizontal" else 0,
            "spud_date": p_start.date() - timedelta(days=rng.randint(30, 900)),
            "latitude": lat0 + rng.gauss(0, 0.4), "longitude": lon0 + rng.gauss(0, 0.4),
            "status": rng.choices(["producing", "shut_in", "workover"], [88, 8, 4])[0]})
        params[wid] = dict(qi=rng.uniform(250, 1600), D=rng.uniform(0.0006, 0.003), gor=rng.uniform(0.6, 3.5),
                           wc0=rng.uniform(0.1, 0.5), choke=rng.choice([16, 20, 24, 32, 40, 48]))

    prod = []
    for w in wells:
        wid, p, down = w["well_id"], params[w["well_id"]], 0
        for d in range(days):
            hours = 24.0
            if down > 0:
                hours, down = rng.choice([0, 0, 6, 12]), down - 1
            elif rng.random() < 0.008:
                down, hours = rng.randint(1, 5), rng.choice([0, 4, 10])
            oil = p["qi"] * math.exp(-p["D"] * d) * rng.gauss(1, 0.04) * hours / 24
            gas = oil * p["gor"] * (1 + 0.0004 * d) * rng.gauss(1, 0.05)
            wc = min(0.92, p["wc0"] + 0.0007 * d)
            water = oil * wc / (1 - wc) * rng.gauss(1, 0.08)
            tubing = (100 + 700 * math.exp(-0.0015 * d)) * rng.uniform(0.93, 1.07)
            wid_out = f"W-{rng.randint(9000, 9999)}" if m.hit(0.01, "orphan_foreign_keys") else wid
            prod.append({"well_id": wid_out, "prod_date": (p_start + timedelta(days=d)).date(),
                         "oil_bbl": oil, "gas_mcf": gas, "water_bbl": water, "hours_on": hours,
                         "choke_64ths": p["choke"], "tubing_pressure_psi": tubing,
                         "casing_pressure_psi": tubing * rng.uniform(1.1, 1.4)})

    wti, hh, prices = rng.uniform(55, 95), rng.uniform(2, 5), []
    for d in range(days):
        wti = clamp(wti + rng.gauss(0, 1.2), 30, 140)
        hh = clamp(hh + rng.gauss(0, 0.08), 1, 9)
        prices.append({"price_date": (p_start + timedelta(days=d)).date(), "wti_usd_per_bbl": wti,
                       "henry_hub_usd_per_mmbtu": hh})

    sensors, secs = [], max(1, int((c.end - p_start).total_seconds()))
    for i in range(1, c.rows // 2 + 1):
        stype = rng.choice(["tubing_pressure", "casing_pressure", "wellhead_temp", "flow_rate"])
        if stype.endswith("pressure"):
            val, unit = rng.uniform(150, 2800), "psi"
            if m.hit(0.12, "mixed_units_in_sensor_data"):
                val, unit = rng.choice([(val * 6.895, "kPa"), (val * 0.0689, "bar")])
        elif stype == "wellhead_temp":
            val, unit = rng.uniform(85, 215), "F"
            if m.hit(0.12, "mixed_units_in_sensor_data"):
                val, unit = (val - 32) * 5 / 9, "C"
        else:
            val, unit = rng.uniform(40, 1500), "bbl/d"
            if m.hit(0.12, "mixed_units_in_sensor_data"):
                val, unit = val * 0.159, "m3/d"
        if m.hit(0.01, "sensor_spikes"):
            val *= 50
        if m.hit(0.03, "unit_label_missing"):
            unit = None
        sensors.append({"reading_id": f"R{i:07d}", "well_id": rng.choice(wells)["well_id"],
                        "ts": p_start + timedelta(seconds=rng.randrange(secs)), "sensor_type": stype,
                        "value": val, "unit": unit})

    write_table(c, "wells", wells, {
        "well_id": "id", "basin": "cat", "field": "text", "operator": "cat", "well_type": "cat",
        "lateral_length_ft": "int", "spud_date": "date", "latitude": "geo", "longitude": "geo", "status": "cat"})
    write_table(c, "daily_production", prod, {
        "well_id": "id", "prod_date": "date", "oil_bbl": "num", "gas_mcf": "num", "water_bbl": "num",
        "hours_on": "num", "choke_64ths": "int", "tubing_pressure_psi": "num", "casing_pressure_psi": "num"})
    write_table(c, "commodity_prices", prices, {
        "price_date": "date", "wti_usd_per_bbl": "money", "henry_hub_usd_per_mmbtu": "money"})
    write_jsonl(c, "sensor_readings", sensors, {
        "reading_id": "id", "well_id": "id", "ts": "ts_any", "sensor_type": "cat", "value": "num", "unit": "cat"})
    return {"wells": n_w, "days": days, "basins": chosen}


# ----------------------------------------------------------------------------
# Domain: SHIPPING
# ----------------------------------------------------------------------------
PORTS = {"SGSIN": ("Singapore", 1.26, 103.84), "NLRTM": ("Rotterdam", 51.95, 4.14),
         "CNSHA": ("Shanghai", 31.23, 121.47), "USLAX": ("Los Angeles", 33.74, -118.27),
         "AEJEA": ("Jebel Ali", 25.01, 55.06), "DEHAM": ("Hamburg", 53.54, 9.97),
         "USNYC": ("New York", 40.67, -74.04), "KRPUS": ("Busan", 35.10, 129.04),
         "INMUN": ("Mundra", 22.74, 69.70), "BRSSZ": ("Santos", -23.96, -46.30),
         "ZADUR": ("Durban", -29.87, 31.03), "JPTYO": ("Tokyo", 35.62, 139.78),
         "AUSYD": ("Sydney", -33.97, 151.21), "EGPSD": ("Port Said", 31.26, 32.30),
         "ESVLC": ("Valencia", 39.45, -0.32), "CAVAN": ("Vancouver", 49.29, -123.11)}
VESSEL_TYPES = {  # capacity dwt range, speed knots range, freight rate USD/ton/nm range, cargo options
    "container": ((30000, 190000), (16, 22), (0.008, 0.02), ["electronics", "apparel", "machinery", "food_products"]),
    "bulk_carrier": ((50000, 200000), (11, 15), (0.002, 0.006), ["coal", "grain", "iron_ore"]),
    "tanker": ((40000, 300000), (12, 15), (0.003, 0.008), ["crude_oil", "lng", "chemicals"]),
    "general_cargo": ((8000, 30000), (11, 16), (0.006, 0.014), ["steel_coils", "timber", "project_cargo"]),
    "ro_ro": ((10000, 30000), (16, 20), (0.007, 0.015), ["vehicles", "heavy_equipment"])}
SHIP_ADJ = ["Ocean", "Pacific", "Nordic", "Golden", "Silver", "Eastern", "Atlantic", "Grand"]
SHIP_NOUN = ["Pioneer", "Voyager", "Star", "Meridian", "Horizon", "Spirit", "Navigator", "Titan"]
FLAGS = ["Panama", "Liberia", "Marshall Islands", "Singapore", "Malta", "Hong Kong", "Bahamas"]


def haversine_nm(a, b):
    (la1, lo1), (la2, lo2) = map(lambda p: (math.radians(p[1]), math.radians(p[2])), (a, b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 3440.065 * math.asin(math.sqrt(h))


def gen_shipping(c):
    rng, m = c.rng, c.m
    port_codes = rng.sample(list(PORTS), rng.randint(8, len(PORTS)))
    cong = {p: rng.uniform(0, 1.5) for p in port_codes}
    bunker = rng.uniform(500, 700)
    vessels = []
    for i in range(clamp(c.rows // 80, 10, 120)):
        vt = rng.choice(list(VESSEL_TYPES))
        cap_r, spd_r, _, _ = VESSEL_TYPES[vt]
        vessels.append({"imo": 9000000 + rng.randint(100000, 999999), "vessel_name": f"MV {rng.choice(SHIP_ADJ)} {rng.choice(SHIP_NOUN)}",
                        "vessel_type": vt, "flag": rng.choice(FLAGS), "built_year": rng.randint(1998, 2023),
                        "capacity_dwt": rng.randint(*cap_r), "operator": f"{rng.choice(PREFIXES)} {rng.choice(SUFFIXES['shipping'])}",
                        "_speed": rng.uniform(*spd_r)})
    ts = TimeSampler(rng, c.start, c.end, [1] * 24)
    cutoff = c.end + timedelta(days=1)
    shipments, internal = [], []
    for i in range(1, c.rows + 1):
        v = rng.choice(vessels)
        _, _, rate_r, cargos = VESSEL_TYPES[v["vessel_type"]]
        o, d = rng.sample(port_codes, 2)
        dist = haversine_nm(PORTS[o], PORTS[d]) * 1.25
        dep = ts()
        sail_h = dist / v["_speed"]
        planned = dep + timedelta(hours=sail_h)
        r = rng.random()
        delay = rng.uniform(0, 4) if r < 0.6 else rng.expovariate(1 / 14) if r < 0.9 else rng.expovariate(1 / 60)
        delay += cong[d] * rng.uniform(0, 18)
        actual = planned + timedelta(hours=delay)
        if rng.random() < 0.02:
            status, actual, delay = "cancelled", None, None
        elif actual > cutoff:
            status, actual, delay = "in_transit", None, None
        else:
            status = "delayed" if delay > 6 else "delivered"
        weight = v["capacity_dwt"] * rng.uniform(0.4, 0.95)
        freight = weight * dist * rng.uniform(*rate_r)
        fuel = sail_h / 24 * (v["capacity_dwt"] / 1500) * bunker
        if m.hit(0.03, "mixed_units_tonnes_vs_lbs"):
            weight *= 2204.6
        vimo = v["imo"]
        if m.hit(0.015, "orphan_foreign_keys"):
            vimo = 9999000 + rng.randint(0, 999)
        shipments.append({
            "shipment_id": f"SH{i:07d}", "vessel_imo": vimo, "origin_port": o, "dest_port": d,
            "departure_ts": dep, "planned_arrival_ts": planned, "actual_arrival_ts": actual,
            "cargo_type": rng.choice(cargos), "weight_tons": weight, "distance_nm": dist,
            "freight_cost_usd": freight, "fuel_cost_usd": fuel, "delay_hours": delay, "status": status,
            "is_hazmat": v["vessel_type"] in ("tanker",) or rng.random() < 0.05})
        internal.append((f"SH{i:07d}", v, o, d, dep, planned))

    pings = []
    for sid, v, o, d, dep, planned in rng.sample(internal, min(len(internal), c.rows // 4)):
        fr = sorted(rng.random() for _ in range(rng.randint(3, 8)))
        (_, la1, lo1), (_, la2, lo2) = PORTS[o], PORTS[d]
        for f in fr:
            pings.append({"shipment_id": sid, "imo": v["imo"], "ts": dep + (planned - dep) * f,
                          "lat": la1 + (la2 - la1) * f + rng.gauss(0, 0.4),
                          "lon": lo1 + (lo2 - lo1) * f + rng.gauss(0, 0.4),
                          "speed_knots": max(0, rng.gauss(v["_speed"], 1.2)),
                          "heading_deg": rng.uniform(0, 360)})

    ports_tbl = [{"port_code": p, "port_name": PORTS[p][0], "latitude": PORTS[p][1], "longitude": PORTS[p][2],
                  "avg_congestion_days": cong[p]} for p in port_codes]
    vessels_out = [{k: v for k, v in x.items() if not k.startswith("_")} for x in vessels]

    write_table(c, "ports", ports_tbl, {"port_code": "id", "port_name": "text", "latitude": "geo",
                                        "longitude": "geo", "avg_congestion_days": "num"})
    write_table(c, "vessels", vessels_out, {
        "imo": "id", "vessel_name": "text", "vessel_type": "cat", "flag": "cat", "built_year": "int",
        "capacity_dwt": "int", "operator": "cat"})
    write_table(c, "shipments", shipments, {
        "shipment_id": "id", "vessel_imo": "id", "origin_port": "cat", "dest_port": "cat",
        "departure_ts": "datetime", "planned_arrival_ts": "datetime", "actual_arrival_ts": "datetime",
        "cargo_type": "cat", "weight_tons": "num", "distance_nm": "num", "freight_cost_usd": "money",
        "fuel_cost_usd": "money", "delay_hours": "num", "status": "cat", "is_hazmat": "bool"})
    write_jsonl(c, "ais_positions", pings, {
        "shipment_id": "id", "imo": "id", "ts": "ts_any", "lat": "geo", "lon": "geo",
        "speed_knots": "num", "heading_deg": "num"})
    return {"ports": len(port_codes), "vessels": len(vessels), "bunker_usd_per_ton": round(bunker, 2)}


# ----------------------------------------------------------------------------
# Domain: STREAMING (video/music platform)
# ----------------------------------------------------------------------------
STREAM_HOUR_W = [4, 2, 1, 1, 1, 1, 2, 3, 3, 3, 3, 4, 5, 5, 5, 6, 7, 9, 11, 13, 14, 13, 9, 6]
GENRES = ["drama", "comedy", "action", "sci-fi", "thriller", "documentary", "romance", "horror", "animation"]
T1 = ["Midnight", "Broken", "Hidden", "Last", "Silent", "Electric", "Crimson", "Lost", "Wild", "Neon"]
T2 = ["Horizon", "Empire", "Signal", "Garden", "Protocol", "Echoes", "Harvest", "Circuit", "Kingdom", "Tide"]
DEVICES = ["smart_tv", "mobile", "web", "tablet", "console"]
CDN_NODES = [f"edge-{r}-{n:02d}" for r in ("us", "eu", "ap") for n in (1, 2, 3)]


def gen_streaming(c):
    rng, m = c.rng, c.m
    plans = {"free": 0.0, "basic": 7.99, "standard": 12.99, "premium": 17.99}
    countries = ["US", "UK", "DE", "FR", "BR", "IN", "JP", "MX", "CA", "ES"]
    ccw = [30, 10, 8, 6, 10, 12, 6, 6, 6, 6]
    users = []
    for i in range(1, clamp(c.rows // 14, 60, 25000) + 1):
        plan = rng.choices(list(plans), [38, 24, 22, 16])[0]
        churn = None
        if plan != "free" and rng.random() < 0.12:
            churn = c.start.date() + timedelta(days=rng.randint(0, max(1, (c.end - c.start).days)))
        users.append({"user_id": f"U{i:06d}", "signup_date": c.start.date() - timedelta(days=rng.randint(0, 1200)),
                      "plan": plan, "country": rng.choices(countries, ccw)[0],
                      "birth_year": rng.randint(1950, 2008), "device_pref": rng.choice(DEVICES), "churn_date": churn})
    content = []
    for i in range(1, rng.randint(80, 300) + 1):
        ctype = rng.choices(["movie", "series", "documentary", "live"], [35, 50, 10, 5])[0]
        dur = {"movie": (80, 170), "series": (22, 60), "documentary": (40, 100), "live": (90, 180)}[ctype]
        content.append({"content_id": f"CT{i:05d}", "title": f"{rng.choice(T1)} {rng.choice(T2)}",
                        "content_type": ctype, "genre": rng.choice(GENRES), "duration_min": rng.randint(*dur),
                        "release_year": rng.randint(1990, c.end.year),
                        "maturity_rating": rng.choice(["G", "PG", "PG-13", "R", "TV-MA"]),
                        "license_cost_usd": math.exp(rng.uniform(math.log(2000), math.log(2_000_000)))})

    months, d = [], c.start.replace(day=1)
    while d <= c.end:
        months.append(d.date())
        d = (d + timedelta(days=32)).replace(day=1)
    billing = []
    for u in users:
        if u["plan"] == "free":
            continue
        for mo in months:
            if mo >= u["signup_date"].replace(day=1) and (u["churn_date"] is None or mo <= u["churn_date"]):
                billing.append({"invoice_id": f"INV{len(billing) + 1:07d}", "user_id": u["user_id"],
                                "billing_month": mo, "plan": u["plan"], "amount_usd": plans[u["plan"]],
                                "currency": rng.choices(["USD", "EUR", "GBP"], [80, 12, 8])[0],
                                "payment_status": rng.choices(["paid", "failed", "refunded"], [93, 5, 2])[0]})
        if len(billing) > 30000:
            break

    ts = TimeSampler(rng, c.start, c.end, STREAM_HOUR_W, lambda d: 1.25 if d.weekday() >= 5 else 1.0)
    ucw = list(accumulate(rng.paretovariate(1.6) for _ in users))
    ctcw = list(accumulate(rng.paretovariate(1.3) for _ in content))
    events = []
    while len(events) < c.rows:
        u = rng.choices(users, cum_weights=ucw)[0]
        ct = rng.choices(content, cum_weights=ctcw)[0]
        t0 = ts()
        sid = f"S{rng.getrandbits(40):010x}"
        device = rng.choices(DEVICES, [38, 30, 18, 8, 6])[0]
        total = ct["duration_min"] * 60
        watched = clamp(rng.expovariate(1 / (total * 0.55)), 30, total)
        evs, acc = [("play", 0.0, 0.0)], 0.0
        for p in sorted(rng.uniform(10, watched) for _ in range(rng.choice([0, 0, 1, 2, 3]))):
            evs.append(("pause", p, p + acc))
            acc += rng.uniform(5, 600)
            evs.append(("resume", p, p + acc))
        if rng.random() < 0.15:
            bp = rng.uniform(5, watched)
            evs.append(("buffer", bp, bp + acc))
        if rng.random() < 0.02:
            ep = rng.uniform(5, watched)
            evs.append(("error", ep, ep + acc))
        evs.append(("stop", watched, watched + acc))
        evs.sort(key=lambda e: e[2])
        bitrate = {"smart_tv": 8000, "console": 8000, "web": 5000, "tablet": 3500, "mobile": 2500}[device]
        uid, cid = u["user_id"], ct["content_id"]
        if m.hit(0.01, "orphan_foreign_keys"):
            uid = f"U{rng.randint(900000, 999999)}"
        if m.hit(0.01, "orphan_foreign_keys"):
            cid = f"CT{rng.randint(90000, 99999)}"
        for typ, pos, off in evs:
            events.append({
                "event_id": str(uuid.UUID(int=rng.getrandbits(128), version=4)), "session_id": sid,
                "user_id": uid, "content_id": cid, "event_type": typ, "event_ts": t0 + timedelta(seconds=off),
                "position_sec": int(pos), "device": device,
                "bitrate_kbps": int(bitrate * rng.uniform(0.4, 1.2)), "country": u["country"],
                "cdn_node": rng.choice(CDN_NODES),
                "ad_impressions": rng.randint(1, 3) if u["plan"] == "free" and typ in ("play", "resume") else 0,
                "buffer_ms": rng.randint(200, 9000) if typ == "buffer" else None})

    def maybe_nested(r):  # schema drift: some producers emit a newer nested v2 payload
        if not m.hit(0.3, "schema_drift_nested_v2_events"):
            return r
        return {"event_id": r["event_id"], "session_id": r["session_id"],
                "user": {"id": r["user_id"], "country": r["country"]}, "content": {"id": r["content_id"]},
                "event": {"type": r["event_type"], "ts": r["event_ts"]},
                "playback": {"position_sec": r["position_sec"], "bitrate_kbps": r["bitrate_kbps"],
                             "device": r["device"], "cdn_node": r["cdn_node"], "buffer_ms": r["buffer_ms"]},
                "ads": {"impressions": r["ad_impressions"]}}

    write_table(c, "users", users, {
        "user_id": "id", "signup_date": "date", "plan": "cat", "country": "cat", "birth_year": "int",
        "device_pref": "cat", "churn_date": "date"})
    write_table(c, "content_catalog", content, {
        "content_id": "id", "title": "text", "content_type": "cat", "genre": "cat", "duration_min": "int",
        "release_year": "int", "maturity_rating": "cat", "license_cost_usd": "money"})
    write_table(c, "billing", billing, {
        "invoice_id": "id", "user_id": "id", "billing_month": "date", "plan": "cat", "amount_usd": "money",
        "currency": "cat", "payment_status": "cat"})
    write_jsonl(c, "watch_events", events, {
        "event_id": "id", "session_id": "id", "user_id": "id", "content_id": "id", "event_type": "cat",
        "event_ts": "ts_any", "position_sec": "int", "device": "cat", "bitrate_kbps": "int", "country": "cat",
        "cdn_node": "cat", "ad_impressions": "int", "buffer_ms": "int"}, post=maybe_nested)
    return {"users": len(users), "titles": len(content), "plan_prices_usd": plans}


# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------
DOMAINS = {"taxi": gen_taxi, "ecommerce": gen_ecommerce, "oil_gas": gen_oil_gas,
           "shipping": gen_shipping, "streaming": gen_streaming}


def main():
    ap = argparse.ArgumentParser(description="Generate random messy business datasets.")
    ap.add_argument("--domains", nargs="+", choices=list(DOMAINS) + ["all"], default=["all"])
    ap.add_argument("--rows", type=int, default=None, help="base rows per domain (default: random 3000-15000)")
    ap.add_argument("--mess", type=float, default=None, help="messiness 0.0-1.0 (default: random 0.35-1.0)")
    ap.add_argument("--seed", type=int, default=None, help="fix the seed to reproduce a run (default: random)")
    ap.add_argument("--out", default="data/bronze", help="output folder")
    args = ap.parse_args()

    seed = args.seed if args.seed is not None else random.SystemRandom().randrange(2 ** 32)
    master = random.Random(seed)
    level = clamp(args.mess, 0.0, 1.0) if args.mess is not None else round(master.uniform(0.35, 1.0), 2)
    end = datetime.combine(date.today(), datetime.min.time()) - timedelta(days=master.randint(0, 20))
    start = end - timedelta(days=master.randint(60, 540))
    run_dir = Path(args.out)
    run_dir.mkdir(parents=True, exist_ok=True)
    names = list(DOMAINS) if "all" in args.domains else args.domains

    manifest_path = run_dir / "manifest.json"
    manifest = {"domains": {}}
    if manifest_path.exists():  # keep entries for domains not regenerated this run
        try:
            manifest = json.loads(manifest_path.read_text())
        except (json.JSONDecodeError, OSError):
            manifest = {"domains": {}}
    manifest.setdefault("domains", {})

    print(f"Seed: {seed} | messiness: {level} | range: {start.date()} -> {end.date()}")
    for name in names:
        sub = random.Random(master.getrandbits(64))
        rows = args.rows or sub.randint(3000, 15000)
        d = run_dir / name
        if d.exists():
            shutil.rmtree(d)  # always replace the previous files for this domain
        d.mkdir(parents=True)
        ctx = Ctx(sub, Messifier(sub, level), rows, start, end, d)
        info = DOMAINS[name](ctx)
        info["company"] = f"{sub.choice(PREFIXES)} {sub.choice(SUFFIXES[name])}"
        manifest["domains"][name] = {
            "generated_at": datetime.now().isoformat(timespec="seconds"), "seed": seed,
            "messiness_level": level, "date_range": [str(start.date()), str(end.date())],
            "base_rows": rows, "business_context": info, "files": ctx.files,
            "injected_issues": dict(ctx.m.issues.most_common())}
        total_issues = sum(ctx.m.issues.values())
        print(f"  [{name:<9}] {info['company']:<22} {len(ctx.files)} files, {total_issues} injected issues")

    with open(manifest_path, "w") as f:
        json.dump(manifest, f, indent=2, default=str)
    print(f"\nDone -> {run_dir}\nAnswer key (issues injected): {manifest_path}")


if __name__ == "__main__":
    main()