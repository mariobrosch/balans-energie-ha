# Third-party sources and licensing

Balans Energie's implementation and project icon are distributed under the
[project's MIT license](../LICENSE). The following projects were consulted
when researching market behavior, cost calculations and interoperability.

| Reference | Use in Balans Energie | License at the reviewed revision |
| --- | --- | --- |
| [BEVCC](https://github.com/Freekers/BEVCC/tree/80acb489ade9e3b5ce7ee073be85bdab58bea5d8) | Reference for Balans market modes and day-ahead plans | [MIT, copyright 2026 Freekers](https://github.com/Freekers/BEVCC/blob/80acb489ade9e3b5ce7ee073be85bdab58bea5d8/LICENSE) |
| [BE Dashboard](https://github.com/DonDerOp/BEdashboard/tree/4c6c58e43335006e3a0bbbcf4fe4848ecc507ead) | Reference for how the dashboard presents battery results | No reuse license found at the reviewed revision |
| [BE Mijnbatterij](https://github.com/paqpaqpaq/be_mijnbatterij/tree/08b09a06d8539454a2403c0110ca0fbe78251fde) | Reference for API interoperability and the optional all-in tariff assumptions | No reuse license found at the reviewed revision |

The integration implements these behaviors in its own code. The optional
all-in tariff uses the published calculation and numeric assumptions as a
reference. Its [source link](https://github.com/paqpaqpaq/be_mijnbatterij/blob/08b09a06d8539454a2403c0110ca0fbe78251fde/custom_components/be_mijnbatterij/calc.py)
is also recorded alongside the implementation.

The December 2026 review checked the pinned source trees, license files and
overlap with the integration. It found no bundled upstream files or matching
substantive source blocks. Any future import of third-party code should be
reviewed against the license at the imported revision and include its
required notices.

## Electricity price data

Dutch day-ahead prices come from the [Energy-Charts API](https://api.energy-charts.info/).
The API attributes the data to Bundesnetzagentur | SMARD.de under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The integration
converts EUR/MWh to EUR/kWh and carries the attribution on the EPEX sensors.
