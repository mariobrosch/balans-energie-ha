"""Public TenneT comparisons. Never replace account prices with market data."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from html.parser import HTMLParser
import re

from .results import NL

URL = "https://publications.tennet.eu/ords/f"
COLUMNS = ("PRICE_SHORTAGE", "PRICE_SURPLUS")


def query(label):
    day = date.fromisoformat(label).strftime("%d-%m-%Y")
    return {"p": f"100:90035:0:pg_R_93369768093509395:NO::P90035_PTU_DATE_LOC:{day}",
            "pg_min_row": "1", "pg_max_rows": "200", "pg_rows_fetched": "200", "p_lang": "en"}


class _Report(HTMLParser):
    def __init__(self):
        super().__init__()
        self.dates = set()
        self.headings = {}
        self.rows = []
        self.row = {}
        self.field = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "input" and attributes.get("name") == "P90035_PTU_DATE_LOC":
            self.dates.add(attributes.get("value"))
        if tag == "tr":
            self.row = {}
        if tag in ("td", "th"):
            self.field = attributes.get("headers" if tag == "td" else "id")
            self.text = ""

    def handle_data(self, data):
        if self.field:
            self.text += data

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.field:
            target = self.row if tag == "td" else self.headings
            target[self.field] = self.text.strip()
            self.field = None
        if tag == "tr" and "PTU" in self.row:
            self.rows.append(self.row)


def parse(html, label, partial=False):
    report = _Report()
    report.feed(html)
    report.close()
    day = date.fromisoformat(label)
    midnight = datetime.combine(day, datetime.min.time(), NL)
    start = midnight.astimezone(timezone.utc)
    end = (midnight + timedelta(days=1)).astimezone(timezone.utc)
    if (report.dates != {day.strftime("%d-%m-%Y")}
            or any("EUR/MWh" not in report.headings.get(key, "") for key in COLUMNS)
            or not report.rows or (not partial and len(report.rows) != (end-start).total_seconds() // 900)):
        raise ValueError("Incomplete or unexpected settlement table")
    prices = {}
    for index, row in enumerate(report.rows):
        if partial:
            index = int(row["PTU"]) - 1
        stamp = start + timedelta(minutes=index * 15)
        if not start <= stamp < end or stamp in prices:
            raise ValueError("Invalid settlement quarter")
        if (row["PTU"] != str(index + 1)
                or not row["PERIODE"].startswith(stamp.astimezone(NL).strftime("%H:%M-"))):
            raise ValueError("Unexpected settlement interval")
        if partial and any(not row.get(k) for k in COLUMNS):
            continue
        if not all(re.fullmatch(r"-?[0-9]+(?:[.][0-9]+)?", row[key]) for key in COLUMNS):
            raise ValueError("Missing or invalid settlement amount")
        prices[stamp] = tuple(Decimal(row[k])/1000 for k in COLUMNS)
    return prices


def compare(prices, payload, label):
    pricing = payload["pricing"]
    if (payload["period"] != label or payload["interval"] != "day"
            or pricing["include_vat"] is not False or pricing["include_delivery_cost"] is not False):
        raise ValueError("Expected bare provider prices")
    matched = compared = 0
    seen = set()
    for row in payload["day_detail"]["intervals"]:
        stamp = datetime.fromisoformat(row["timestamp"])
        if stamp not in prices or stamp in seen:
            raise ValueError("Quarter mismatch")
        seen.add(stamp)
        detail = row.get("market_breakdown") or {}
        if detail.get("available") is not True or detail.get("include_vat") is not False:
            continue
        for direction, key in enumerate(("purchases", "sales")):
            for item in detail.get(key, []):
                if item.get("market") != "imbalance":
                    continue
                value = item.get("price_eur_per_kwh")
                if type(value) not in (int, Decimal) or not Decimal(value).is_finite():
                    continue
                compared += 1
                matched += int(abs(value - prices[stamp][direction]) <= Decimal("0.000001"))
    if seen != prices.keys():
        raise ValueError("Partial provider result")
    return {"tennet_compared": compared, "tennet_matched": matched}
