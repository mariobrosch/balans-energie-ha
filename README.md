# Balans Energie for Home Assistant

![Balans Energie](custom_components/balans_energie/brand/icon.png)

See the current imbalance value for electricity imports, the last value reported by Balans and a rolling 24-hour chart. The integration includes 26 entities and a dashboard card with Dutch labels. It works without Modbus.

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

## Energy dashboard in 0.11.0

Select **Effective import price (estimate)** for grid consumption and **Effective export price (estimate)** for grid return. Both are current EUR/kWh prices. Keep your existing cumulative kWh meters. The source attribute shows which price was used.

- Import uses the Balans quarter, then Tenergy, then Dutch day-ahead prices. This assumes the raw Balans value is EUR/kWh, including provisional or stale reports for that quarter.
- Export uses Tenergy, then Dutch day-ahead prices. Balans provides no verified quarter-hour export price here.
- Under **Reconfigure**, set each direction separately. The calculation is (source + tax + fee) × (1 + VAT / 100). All adjustments default to zero. Enter deductions as negative fees. Check for tax already included by the source. Estimates can change during a quarter and do not retroactively correct recorded costs.

The purple step line and EPEX market price show unadjusted Dutch day-ahead data. EPEX minimum tomorrow exposes the available quarters in its prices attribute, using Dutch calendar days. No separate integration or token is needed. A public request every 15 minutes retrieves yesterday through tomorrow without dashboard credentials. Cached prices apply only to their own quarters. Missing data leaves gaps.

Source [Energy-Charts](https://api.energy-charts.info/) / Bundesnetzagentur | SMARD.de under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Converted from EUR/MWh to EUR/kWh.

## Reading the dashboard

The integration requests the Balans price list once a minute. The original entities show the raw import value for the current quarter, the latest available import value, its age in whole minutes, the number of priced quarters, the last successful update and the connection status. Check `provisional` and `fresh` for the provider's status. A successful connection can still return an empty quarter.

After a restart the integration reconstructs the latest value from the available history. Age starts at `updatedAt` when available, otherwise at the quarter start. The `age_source` attribute identifies which timestamp was used.

### Market estimates in 0.10.0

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

## Experimental market signals

The four additional sensors leave the 0.11.0 Energy estimates unchanged. Those legacy estimates can still fall back to spot prices without a confirmed plan.

* **Observed market signals** lists positive directions. Check the four attributes for import and export under aFRR and dynamic plans. Null means missing evidence. Complete empty discovery means no activation observed through the indicated time. A plan is not a measured flow.
* **Export imbalance raw value** and the raw attributes preserve dashboard numbers without assuming a billing unit.
* **Indicative market import** and **Indicative market export** use current Tenergy minutes. Simulated aFRR cases reverse the normal take/feed selection. Actual activations still require field verification. Combined plans and dynamic export have no estimate. Only a confirmed dynamic import plan missing a provider value permits an EPEX estimate. A reported dynamic price remains raw pending unit verification.

Evidence expires after three minutes at selection time. The first three minutes of Tenergy data in each quarter are excluded for possible lag. Five-minute polling can produce gaps. No settlement or tariff adjustment is implied. During dashboard outages after setup, public EPEX and indicative Tenergy export can still update.

If login returns no installation ID, the summary checks the customer index for a single dashboard link. With multiple installations, select the ID explicitly through reconfiguration.

Run `python -m unittest discover -s tests` with requirements-dev.txt installed. Open tests/card.html via a local HTTP server to run the browser checks.
