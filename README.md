# Balans Energie for Home Assistant

[![Latest stable release](https://img.shields.io/github/v/release/mariobrosch/balans-energie-ha)](https://github.com/mariobrosch/balans-energie-ha/releases/latest)

![Balans Energie](custom_components/balans_energie/brand/icon.png)

See the current imbalance value for electricity imports, the last value reported by Balans and a rolling 24-hour chart. The integration includes 29 entities by default and a dashboard card with Dutch labels. It works without Modbus.

<img src="docs/dashboard.png" width="460" alt="Example showing Balans values and orange Tenergy estimates and a purple EPEX line on a quarter-hour chart">

*The screenshot uses fictional data. Gaps indicate missing values.*

This independent, experimental integration uses the Balans Energie customer dashboard. Changes to the login page or data format may interrupt service. **Do not use these values for billing or automated battery control.** The unit, tax treatment and relationship between the raw imbalance value and your contract price remain unverified.

## Installation

You need Home Assistant 2026.12.1 or later and a Balans Energie dashboard account.

1. In **Settings → Marketplace**, add `https://github.com/mariobrosch/balans-energie-ha` as a custom integration repository.
2. Install **Balans Energie** and restart Home Assistant.
3. Go to **Settings → Devices & services → Add integration** and select **Balans Energie**.
4. Sign in. Leave the installation ID blank for automatic detection.
5. Under **Edit dashboard → Add card**, choose **Balans Energie**. Refresh your browser if the card does not appear after an update.

For manual installation, copy `custom_components/balans_energie` into `config/custom_components/`, restart Home Assistant and continue from step 3.

## Home Assistant Energy dashboard

Select **Effective import price (estimate)** for grid consumption and **Effective export price (estimate)** for grid return. Both are current EUR/kWh prices. Keep your existing cumulative kWh meters. The source attribute shows which price was used.

- Import uses the Balans quarter, then Tenergy, then Dutch day-ahead prices. This assumes the raw Balans value is EUR/kWh, including provisional or stale reports for that quarter.
- Export uses Tenergy, then Dutch day-ahead prices. Balans provides no verified quarter-hour export price here.
- Under **Reconfigure**, set each direction separately. The calculation is (source + tax + fee) × (1 + VAT / 100). All adjustments default to zero. Enter deductions as negative fees. Check for tax already included by the source. Estimates can change during a quarter and do not retroactively correct recorded costs.

The purple step line and EPEX market price show unadjusted Dutch day-ahead data. EPEX minimum tomorrow exposes the available quarters in its prices attribute, using Dutch calendar days. No separate integration or token is needed. A public request every 15 minutes retrieves yesterday through tomorrow without dashboard credentials. Cached prices apply only to their own quarters. Missing data leaves gaps.

**EPEX minimum next 24 hours** exposes up to 96 published quarters in its `prices` attribute, starting with the current quarter. Each row has an ISO 8601 UTC `start` and an EPEX market price `value` in EUR/kWh. The sensor state is the lowest available price. Automations that need a continuous device run should check for consecutive quarters because unpublished prices are omitted.

Source [Energy-Charts](https://api.energy-charts.info/) / Bundesnetzagentur | SMARD.de under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Converted from EUR/MWh to EUR/kWh.

## Reading the dashboard

The integration requests the Balans price list once a minute. The original entities show the raw import value for the current quarter, the latest available import value, its age in whole minutes, the number of priced quarters, the last successful update and the connection status. Check `provisional` and `fresh` for the provider's status. A successful connection can still return an empty quarter.

After a restart the integration reconstructs the latest value from the available history. Age starts at `updatedAt` when available, otherwise at the quarter start. The `age_source` attribute identifies which timestamp was used.

### Market estimates

A separate session reads the [public Tenergy chart](https://services.tenergy.nl/public.aspx/actualimbalanceprices) at most once every five minutes per installation, without Balans credentials. The original sensors and count still use Balans data exclusively.

| Additional sensor | What it shows |
|---|---|
| Import with estimates | Balans takes priority, including zero and negative values. Tenergy fills missing quarters. |
| Indicative export | The Tenergy export estimate in EUR/kWh, independent of imports. |
| Import source | Balans, Tenergy or `none`. The `history` attribute contains the combined chart data. |
| Import quality | `reported`, `provisional`, `stale`, `unknown`, `indicative` or `missing`. |

Orange bars show Tenergy estimates. The chart provisionally compares raw Balans values with Tenergy prices converted to EUR/kWh. It assumes a three-minute delay, so a reading at 12:02 belongs to the 11:45–12:00 quarter. The next quarter may initially appear empty. Current estimates expire after ten minutes or at the next quarter boundary. If the Balans request fails, the combined sensors become unavailable. Even a reported value may differ from the final invoice.

For multiple accounts, select a dashboard in the card editor or leave the selection automatic to switch on the card.

## Installation ID and diagnostics

The integration tries to read the installation ID from the login redirect. To change it or clear it for automatic detection, open **Devices & services → Balans Energie → ⋮ → Reconfigure**. The full price list works without an ID.

The administrator action `balans_energie.compare_prices` requires one loaded live account. It compares the last list with up to two synchronization requests. An optional installation ID overrides the saved ID for that call only. An empty update says nothing about the complete list. The action does not change prices.

## Rolling 24-hour summary

Since 0.8.0 the integration has requested the dashboard summary every five minutes using the same Balans session. It needs an installation ID. Check that ID if the summary is empty. Quarter-hour values are fetched separately.

The eight summary sensors show average import and export prices, the lowest import price, highest export price and purchase price of electricity sold in EUR/kWh, plus imported, exported and matched energy in kWh. A dash means no value was available. These rolling quantities cannot serve as cumulative meter readings. Price components and matching rules remain unconfirmed. Use the summary checkbox in the card editor to hide this section.

## Upgrading from 0.9.0 or 0.9.1

Since 0.9.2 the integration removes five legacy measurement and diagnostic entities at startup. Update any cards and automations that referenced them. Use a separate local Modbus TCP connection for battery charge, battery power and household consumption. Price sensors keep their IDs.

## Privacy and troubleshooting

Home Assistant stores credentials and the installation ID in its local configuration. Protect your configuration and backups. Session cookies stay in memory. The integration retries login when a session expires, requests new credentials if authentication keeps failing and backs off after server errors.

Report issues with the integration version, Home Assistant version and selected source. Remove personal data and credentials from screenshots and logs.

## Tests

Install `requirements-dev.txt` in a separate virtual environment and run `python -B -m unittest discover -s tests`. Serve the repository over local HTTP and open `tests/card.html` for the card tests.

## License

The code and project icon are available under the [MIT license](LICENSE).

BEVCC, BE Dashboard and BE Mijnbatterij were consulted for behavior and
interoperability. This integration does not bundle their source files. The
[third-party sources and licensing notes](docs/THIRD_PARTY.md) record the
reviewed revisions and the separate attribution for electricity price data.

## Experimental market signals

The experimental market signals are separate from the Energy dashboard price estimates. The Energy estimates can fall back to spot prices without a confirmed plan.

* **Observed market signals** lists positive directions. Check the four attributes for import and export under aFRR and dynamic plans. Null means missing evidence. Complete empty discovery means no activation observed through the indicated time. A plan is not a measured flow.
* **Export imbalance raw value** and the raw attributes preserve dashboard numbers without assuming a billing unit.
* **Indicative market import** and **Indicative market export** use current Tenergy minutes. Simulated aFRR cases reverse the normal take/feed selection. Actual activations still require field verification. Combined plans and dynamic export have no estimate. Only a confirmed dynamic import plan missing a provider value permits an EPEX estimate. A reported dynamic price remains raw pending unit verification.

Evidence expires after three minutes at selection time. The first three minutes of Tenergy data in each quarter are excluded for possible lag. Five-minute polling can produce gaps. No settlement or tariff adjustment is implied. During dashboard outages after setup, public EPEX and indicative Tenergy export can still update.

If login returns no installation ID, the summary checks the customer index for a single dashboard link. With multiple installations, select the ID explicitly through reconfiguration.

Run `python -m unittest discover -s tests` with requirements-dev.txt installed. Open tests/card.html via a local HTTP server to run the browser checks.

## Provider results and settlement checks

The provider day, month and year sensors show savings against a fixed contract as reported by Balans. Their attributes include the alternative dynamic comparison, energy and monetary amounts when available. They are snapshots, not cumulative meters. Each period is requested separately with VAT and delivery included. The day sensor uses the latest processed day within the current month. An empty month leaves the day unknown. Do not sum daily comparisons to estimate monthly results.

Every two hours, the results coordinator checks the latest completed day against its quarter amounts. It separately compares bare imbalance prices with the [public TenneT settlement table](https://www.tennet.eu/nl-en/settlement-prices-table) for that date. Only the date is requested from TenneT using the public session. No account information is sent. The comparison skips day-ahead, aFRR and unpriced rows. The number of compared prices counts both directions, so it can exceed the number of quarters. Missing checks never change provider values. Live market evidence remains indicative. Completed observations are kept locally for up to 90 days per installation, including the latest correction and revision count. This archive is separate from billing data.

The card editor has separate switches for market signals and results. YAML options are `show_market` and `show_results` (both default to true). Refresh the browser after updating.

### Local meters

Use **Reconfigure** to select P1 import/export, battery charge/discharge and PV cumulative counters (Wh or kWh), SOC (%) and power (W or kW). The two sign switches normalize positive grid power to import and positive battery power to discharge. Leave unused sources empty. An optional coverage sensor reports the fraction of selected sensors with compatible readings reported within ten minutes. Its attributes contain normalized snapshots. This is not interval coverage. Do not use the instantaneous readings as energy totals.

### Local day preview

The admin action `balans_energie.preview_day` takes one explicit scenario. No account, external request or database write is required for the calculation. The action returns a subtotal only for the consecutive prefix of valid intervals. An incomplete result must not be interpreted as a full day. This example intentionally covers one quarter.

```yaml
action: balans_energie.preview_day
data:
  scenario:
    date: "2026-12-19"
    opening_kwh: 0
    opening_eur: 0
    eta_in: 0.95
    eta_out: 0.94
    intervals:
      - start: "2026-12-18T23:00:00Z"
        grid_in: 1.5
        grid_out: 0
        solar: 0
        load: 0.5
        charge: 1
        discharge: 0
        buy: 0.14
        sell: 0.08
```

All example values are fictional. Use explicit opening DC stock and cost, measured efficiencies, AC energy in kWh and applicable buy/sell prices in EUR/kWh. Start at Amsterdam midnight, using timestamps with offset, in quarter-hour order. Provide 92, 96 or 100 quarters as applicable. A missing interval, energy imbalance or reversal within a quarter stops the calculation. PV serves load before charging. PV charging incurs foregone export income. Charging expenses remain in stock until discharge at weighted average cost. Losses are energy quantities and are not deducted again. No fixed charges, depreciation or unverified bonuses are included.

There is no automatic conversion from the selected meters to a validated inventory, no Mijnbatterij transfer from this preview. Existing integrations and writers remain independent.

## Offline history rehearsal

The admin action `balans_energie.preview_history` is a local replay for an isolated test configuration. It reads a prepared `balans_energie_replay.json.gz` in the HA config directory. There is no background job, automatic data sharing or HTTP transport. Do not put credentials in the fixture. The output contains estimates and mock decisions. Neither `test` nor `invalid` triggers any external request.

The private input contains consecutive completed days, ordered cumulative battery meters and SOC, signed battery DC and inverter AC power (positive discharge), grid power (positive import), bare quarter prices, and a dated fee and multiplier. Use only a separate AC solar installation or a dataset where the inverter power is isolated from PV. Prices are EUR/kWh, power W, energy kWh, times Unix seconds and dates Amsterdam local dates. For the conversion from an already filtered local extract see `tools/prepare_history.py`. The start date is inclusive and the end date exclusive. The two days before the analysis provide a replacement-cost scenario. Do not treat it as the original purchase cost.

Run from a disposable copy containing the code and prepared input with the Home Assistant test dependencies. `PYTHONPATH=. python3 tools/rehearse.py` registers the service locally, denies socket connections, checks cash and inventory conservation and recalculates with an opening price one cent higher. The validation script expects an additional day of observations after the price period. Use an isolated container without networking for the rehearsal. Run `python3 -m unittest discover -s tests -p test_offline.py` for synthetic checks. All data files must stay outside the repository.

## Battery estimates from Recorder

In Balans Energie, choose **Reconfigure** and select six distinct recorded sensors:
grid power (positive import), battery DC power and battery inverter AC power (positive
discharge), battery SOC, and cumulative battery charge and discharge. Use the sign
switches if needed. The AC sensor must measure the battery inverter separately from PV.
Power is accepted in W or kW, energy in kWh or Wh, and SOC in percent.

Balans Energie reads local Recorder history and caches measured quarters in Home Assistant.
Keep all six sensors in Recorder. The first calculation needs two days for opening
stock and enough complete charge and discharge observations to fit efficiency.
Missing readings and prices can make the battery result unavailable. The configured
import and export adjustments apply to bare prices. Without adjustments, results
are labelled as a reference and are ineligible for automatic Mijnbatterij sharing.
A previous installation can retire the standalone collector when the sensors have
been selected and the Recorder calculation has been verified.

The model fits separate charge and discharge energy per SOC point over up to 28 completed days. It uses the median of one-, two- and three-hour fits. At local midnight the energy is reconciled to measured SOC while remaining costs carry forward. Prior-day charging prices approximate unknown initial costs. Results change with better prices or calibration. Current stock is modelled between daily corrections and may differ from measured SOC. A reference price scenario is explicitly marked on the card. Estimates are unsuitable for billing or battery control.

## Optional Mijnbatterij sharing

Use Configure on the Balans Energie entry. A working Recorder-based battery calculation is required.
Off makes no drafts. Offline validates local drafts without a key or network request to Mijnbatterij.
Sync requires a separate API key and consent. Stop all other publishers first, including browser scripts and other HA instances.
Results may be public. Protect your HA configuration and backups, which include credentials.
An empty password field retains the saved key even in local mode. Use Delete saved key to clear it. The battery result sensor reports mode, sync_status,
last_upload, last_error, coverage and price_sources. Timestamps are local Dutch time.

Automatic sync shares live totals after closed quarters and the previous day, starting with the activation date.
It sends savings, battery result, charged/discharged energy, live SOC and grid totals, and closed-day quarter energy.
It skips reference scenarios and coverage below 99%. All published financial results are estimates.
Optional corrections require improved quality and matching prior uploads. The adapter checks existing days
before posting. The remote API cannot guarantee atomic exclusion of concurrent writers.

For history, run the admin action balans_energie.mijnbatterij_day with entry_id and date.
The preview compares local and remote values in sync only. Repeat with the returned token and confirm enabled
within ten minutes to submit one unchanged day. Unrecognized existing results are protected.
Offline never contacts Mijnbatterij, including when confirming. No historical range is automatically imported.

## Battery periods and price status

With show_battery enabled, show_periods displays the battery result for the day, month and year.
Select a period for its trading and savings split. show_quality controls the price breakdown.
Both options default to true. Calendar dates follow Europe/Amsterdam and the last closed meter quarter.
Partial totals count only calculated days, including the current partial day when available.
Closed daily summaries are retained locally for the current year beyond the rolling meter window.
Recalculation replaces summaries inside the window. No pre-installation totals are inferred.

Each quarter is counted once. All required directions must have closed Balans prices to count as final.
A published TenneT settlement is shown separately when no provisional price is required.
Live Balans and Tenergy estimates remain provisional. Missing required prices take priority over other
categories. Quarters with no priced battery flow are separate. The battery result remains indicative,
distinct from provider savings versus a fixed contract. Existing Energy sensor IDs and statistics are unchanged.

## Contract reporting

Configure the start date in the entry options. The default is the first day supported by the recorded measurements and opening inventory.
This changes reporting only. Earlier data can still contribute to opening inventory.
Changing the reporting date or later price revisions can cause a step in cumulative statistics.
The show_earnings graphs display up to 31 daily and contract-to-date results.
show_audit compares local grid costs with up to seven completed days of the current Balans month.
Provider savings versus fixed and local battery savings use different baselines.
The four additional signed EUR sensors use monetary device class and total state class.
Do not add battery savings or charging costs to the grid bill a second time.
Recorder statistics begin when these sensors are installed. No historic statistics are rewritten.

The optional **BE Mijnbatterij all-in** setting uses the original project's price
formula in place of manual adjustments. It applies the included 2025–2027 energy
tax table, 21% VAT and a €0.02/kWh surcharge or deduction. The net-metering option
adds the energy-tax component to feed-in through 2026. These are tariff assumptions
for the battery model. For other years, configure manual rates.
