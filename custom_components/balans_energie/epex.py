"""Dutch day-ahead prices from Energy-Charts and indicative dashboard rates."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

URL = "https://api.energy-charts.info/price"
ATTRIBUTION = "Energy-Charts.info / Bundesnetzagentur | SMARD.de · CC BY 4.0"
NL = ZoneInfo("Europe/Amsterdam")
TARIFFS = ("import_tax", "import_fee", "import_vat", "export_tax", "export_fee", "export_vat")
PRICE_KEYS = ("epex_price", "epex_tomorrow", "effective_import", "effective_export", "epex_next_24h")


def query(now):
    today = now.astimezone(NL).date()
    return {"bzn": "NL", "start": (today - timedelta(days=1)).isoformat(),
            "end": (today + timedelta(days=1)).isoformat()}


def parse_prices(data):
    if data["unit"].replace(" ", "") != "EUR/MWh":
        raise ValueError("Unexpected price unit")
    prices = {}
    for stamp, value in zip(data["unix_seconds"], data["price"], strict=True):
        if type(stamp) is not int or stamp % 900:
            raise ValueError("Invalid quarter")
        if value is None:
            continue
        if type(value) not in (int, float) or not -15000 <= value <= 15000:
            raise ValueError("Invalid price")
        prices[stamp] = Decimal(str(value)) / 1000
    return prices


def select(values, prices, now, config):
    start = int(now.timestamp()) // 900 * 900
    tomorrow = now.astimezone(NL).date() + timedelta(days=1)
    history, forecast, next_24h = [], [], []
    for stamp, price in sorted(prices.items()):
        moment = datetime.fromtimestamp(stamp, timezone.utc)
        point = {"start": moment.isoformat(), "value": str(price)}
        if start - 95 * 900 <= stamp <= start:
            history.append(point)
        if moment.astimezone(NL).date() == tomorrow:
            forecast.append(point)
        if start <= stamp < start + 96 * 900:
            next_24h.append(point)
    spot = prices.get(start)
    values.update(epex_price=spot, epex_history=history, epex_forecast=forecast,
                  epex_tomorrow=min((Decimal(p["value"]) for p in forecast), default=None),
                  epex_next_24h=min((Decimal(p["value"]) for p in next_24h), default=None),
                  epex_next_24h_prices=next_24h)
    for direction, key, source in (
        ("import", "selected_import", values["import_source"]),
        ("export", "indicative_export", "Tenergy"),
    ):
        base = values[key]
        if base is None:
            base, source = spot, "EPEX" if spot is not None else "none"
        tax, fee, vat = (Decimal(str(config.get(f"{direction}_{k}", 0)))
                         for k in ("tax", "fee", "vat"))
        rate = None if base is None else (base + tax + fee) * (1 + vat / 100)
        values[f"effective_{direction}"] = rate
        values[f"effective_{direction}_source"] = source
