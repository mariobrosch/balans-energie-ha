"""Dashboard sensors."""
from decimal import Decimal
from hashlib import sha256

from homeassistant.components.sensor import SensorStateClass, SensorDeviceClass, SensorEntity, SensorEntityDescription
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.util import dt as dt_util

from .coordinator import BatteryCoordinator, ResultsCoordinator, SummaryCoordinator
from .results import RESULT_KEYS
from .meters import METERS
from .measurements import configured
from .epex import ATTRIBUTION, PRICE_KEYS
from .entity import BalansEntity
from .live import SUMMARY_FIELDS

SENSORS = (
    SensorEntityDescription(key="onbalans_import", translation_key="onbalans_import"),
    SensorEntityDescription(key="price_count", translation_key="price_count",
                            entity_category=EntityCategory.DIAGNOSTIC),
    SensorEntityDescription(key="last_import", translation_key="last_import"),
    SensorEntityDescription(key="price_age", translation_key="price_age",
                            device_class=SensorDeviceClass.DURATION,
                            native_unit_of_measurement=UnitOfTime.MINUTES,
                            entity_category=EntityCategory.DIAGNOSTIC),
    SensorEntityDescription(
        key="last_update", translation_key="last_update",
        device_class=SensorDeviceClass.TIMESTAMP, entity_category=EntityCategory.DIAGNOSTIC,
    ),
)


INDICATIONS = tuple(
    SensorEntityDescription(
        key=key, translation_key=key,
        native_unit_of_measurement="EUR/kWh" if key == "indicative_export" else None,
    )
    for key in ("selected_import", "indicative_export", "import_source", "import_quality")
)


ENERGY_PRICES = tuple(
    SensorEntityDescription(
        key=key, translation_key=key, native_unit_of_measurement="EUR/kWh",
        suggested_display_precision=5,
    )
    for key in PRICE_KEYS
)


MARKET_KEYS = ("market_mode", "market_import", "market_export", "raw_export")
MARKET_SENSORS = tuple(
    SensorEntityDescription(
        key=key, translation_key=key,
        native_unit_of_measurement="EUR/kWh" if key in ("market_import", "market_export") else None,
    ) for key in MARKET_KEYS
)


SUMMARY_SENSORS = tuple(
    SensorEntityDescription(
        key=key, translation_key=key,
        native_unit_of_measurement="kWh" if field.endswith("Kwh") else "EUR/kWh",
        suggested_display_precision=2,
    )
    for field, key in SUMMARY_FIELDS.items()
)


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(BalansPriceSensor(entry.runtime_data, entry.entry_id, desc) for desc in SENSORS)
    summary = SummaryCoordinator(hass, entry, entry.runtime_data.client)
    await summary.async_refresh()
    async_add_entities(SummarySensor(summary, entry.entry_id, desc) for desc in SUMMARY_SENSORS)
    async_add_entities(BalansPriceSensor(entry.runtime_data, entry.entry_id, desc)
                       for desc in INDICATIONS + ENERGY_PRICES + MARKET_SENSORS)


    if any(entry.data.get(k) for k in METERS):
        async_add_entities([BalansPriceSensor(entry.runtime_data, entry.entry_id,
                            SensorEntityDescription(key="meter_coverage", translation_key="meter_coverage",
                            native_unit_of_measurement="%", entity_category=EntityCategory.DIAGNOSTIC))])
    results = ResultsCoordinator(hass, entry, entry.runtime_data.client)
    await results.async_refresh()
    async_add_entities(ProviderSensor(results, entry.entry_id, SensorEntityDescription(
        key=key, translation_key=key, native_unit_of_measurement="EUR",
        suggested_display_precision=2,
    )) for key in RESULT_KEYS)


    installation = entry.data.get("installation")
    if installation and configured(entry.data) and "recorder" in hass.config.components:
        scope = sha256(installation.encode()).hexdigest()[:16]
        battery = BatteryCoordinator(hass, entry, f"balans-feed-{entry.entry_id}-{scope}", results)
        await battery.async_refresh()
        async_add_entities([BatterySensor(battery, entry.entry_id, SensorEntityDescription(
            key="battery_result", translation_key="battery_result",
            native_unit_of_measurement="EUR", suggested_display_precision=2,
        ))])
        async_add_entities(ContractSensor(battery, entry.entry_id, SensorEntityDescription(
            key="battery_total_"+field, translation_key="battery_total_"+field,
            native_unit_of_measurement="EUR", suggested_display_precision=2,
            device_class=SensorDeviceClass.MONETARY, state_class=SensorStateClass.TOTAL,
        )) for field in ("result", "trading", "savings", "spent"))


class ContractSensor(BalansEntity, SensorEntity):
    """Signed cumulative EUR, including later price revisions."""

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        if data.get("missing_quarters"):
            return None
        return data.get("contract_totals", {}).get(self.entity_description.key.removeprefix("battery_total_"))


class BatterySensor(BalansEntity, SensorEntity):
    """Local estimate, deliberately excluded from cumulative Energy statistics."""

    @property
    def native_value(self):
        row = self.coordinator.data or {}
        return None if row.get("missing_quarters") else row.get("result")

    @property
    def extra_state_attributes(self):
        data = self.coordinator.data if self.coordinator.last_update_success else {}
        return {**(data or {}), "balans_key": "battery_result",
                "balans_entry": self.coordinator.config_entry.entry_id,
                "source": "Balans / TenneT / Tenergy"}


class ProviderSensor(BalansEntity, SensorEntity):
    """Amounts for processed periods only. No cumulative statistics."""

    @property
    def native_value(self):
        return (self.coordinator.data or {}).get(self.entity_description.key, {}).get(
            "savings_vs_fixed_eur")

    @property
    def extra_state_attributes(self):
        key = self.entity_description.key
        row = (self.coordinator.data or {}).get(key, {})
        return {**{k: float(v) if isinstance(v, Decimal) else v for k, v in row.items()},
                "balans_key": key,
                "balans_entry": self.coordinator.config_entry.entry_id,
                "source": "Balans", "comparison": "fixed", "include_vat": True,
                "include_delivery_cost": True, "quality": "provider_reported"}


class SummarySensor(BalansEntity, SensorEntity):
    """Rolling values are snapshots, never cumulative energy meters."""

    @property
    def native_value(self):
        return (self.coordinator.data or {}).get(self.entity_description.key)

    @property
    def extra_state_attributes(self):
        return {"balans_entry": self.coordinator.config_entry.entry_id,
                "balans_key": self.entity_description.key, "window_hours": 24}


class BalansPriceSensor(BalansEntity, SensorEntity):
    @property
    def available(self):
        key = self.entity_description.key
        if key == "meter_coverage":
            return True
        if key in MARKET_KEYS:
            return super().available
        if key in ("epex_price", "epex_tomorrow", "epex_next_24h", "indicative_export"):
            return self.native_value is not None
        return (self.entity_description.key in ("last_update", "last_import", "price_age") or super().available) and (
            self.native_value is not None
        )

    @property
    def native_value(self):
        key = self.entity_description.key
        values = self.coordinator.values
        if key == "meter_coverage":
            count = sum(bool(self.coordinator.config_entry.data.get(k)) for k in METERS)
            return round(len(values.get("meters", {})) * 100 / count) if count else None
        if key == "raw_export":
            return values.get("raw", {}).get("onbalans_export")
        if key in ("market_import", "market_export"):
            estimate = values.get("estimates", {}).get(key[7:])
            return estimate[0] if estimate else None
        if key == "price_age":
            latest = values.get("latest")
            if latest is None:
                return None
            elapsed = dt_util.utcnow() - (latest.updated_at or latest.start)
            return max(0, int(elapsed.total_seconds() // 60))
        return values.get(key)

    @property
    def extra_state_attributes(self):
        key = self.entity_description.key
        values = self.coordinator.values
        attrs = {"source": "dashboard", "balans_key": key,
                 "balans_entry": self.coordinator.config_entry.entry_id}
        if key == "meter_coverage":
            attrs.update(source="HA", **{k + "_" + METERS[k]: v
                                         for k, v in values.get("meters", {}).items()})
            return attrs
        if key in MARKET_KEYS:
            attrs.update(period_start=values.get("selected_start"), settlement=False)
            if not self.coordinator.last_update_success:
                return attrs
            if key in ("market_mode", "raw_export"):
                attrs.update(values.get("signals", {}))
                attrs.update({k: values.get(k) for k in
                              ("covered_quarters", "afrr_quarters", "latest_afrr_ms")})
                attrs.update(raw={k: str(v) for k, v in values.get("raw", {}).items()},
                             unit_verified=False, generated_ms=values.get("generated"),
                             observed_until_ms=values.get("observed_until"))
            else:
                estimate = values.get("estimates", {}).get(key[7:])
                attrs.update(source="none", quality="unknown")
                if estimate:
                    attrs.update(source=estimate[1], quality="indicative", observed_ms=estimate[2])
                    if estimate[1] == "EPEX":
                        attrs["attribution"] = ATTRIBUTION
            return attrs
        if key in PRICE_KEYS:
            attrs.update(source="EPEX", attribution=ATTRIBUTION, period_start=values["selected_start"])
            if key == "epex_price":
                attrs["history"] = values["epex_history"]
            elif key == "epex_tomorrow":
                attrs.pop("period_start")
                attrs["prices"] = values["epex_forecast"]
            elif key == "epex_next_24h":
                attrs.pop("period_start")
                attrs["prices"] = values["epex_next_24h_prices"]
            else:
                attrs.update(source=values[key + "_source"], quality="indicative")
            return attrs
        if key in ("selected_import", "import_source", "import_quality", "indicative_export"):
            export = key == "indicative_export"
            attrs.update(period_start=values["selected_start"],
                         source="Tenergy" if export else values["import_source"],
                         quality="indicative" if export else values["import_quality"],
                         observed_at=values["feed_at" if export else "take_at"])
            if key == "import_source":
                attrs["history"] = values["selected_history"]
            return attrs
        if key == "price_count":
            attrs["history"] = values.get("history", [])
        price = values.get("dashboard_current" if key == "onbalans_import" else "latest")
        if key in ("onbalans_import", "last_import", "price_age") and price:
            attrs["updated_at"] = price.updated_at.isoformat() if price.updated_at else None
            if key == "price_age":
                attrs["age_source"] = "updatedAt" if price.updated_at else "period_start"
            attrs.update(period_start=price.start.isoformat(), period_end=price.end.isoformat(),
                         provisional=price.provisional, fresh=price.fresh)
        return attrs
