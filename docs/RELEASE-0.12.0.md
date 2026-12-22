# Balans Energie 0.12.0

## Changes
- Adds contract reporting, price quality, daily and cumulative charts and four signed EUR totals for installations with a private battery feed.
- Adds optional Mijnbatterij sharing. New installations default to off. Offline previews never contact Mijnbatterij.
- Includes direct Balans and TenneT pricing with provisional Tenergy estimates.

## Installation and migration
Back up Home Assistant first. The local ZIP contains the custom_components directory. Extract into the configuration root, restart and add Balans Energie or retain the existing entry. Refresh the browser. The repository layout remains the HACS installation source.
A clean installation exposes 29 entities. The optional private meter collector requires separate setup. Check contract start and meter coverage before interpreting estimates. No existing Energy statistics are rewritten. Keep sharing off or offline while another publisher is active. To revert, restore the backup and previous component version.

## Local checks
Home Assistant 2026.12.1 and 2026.12.3 passed isolated ZIP installation, UI config flow with simulated credentials, entity registration, reload, unload and shutdown. HACS manifest schemas passed. Hassfest passed without warnings. All 82 unit tests passed.
The HACS action downloader retrieved public main (0.11.0) from GitHub and the unpublished 0.12.0b15 archive via loopback HTTP. All 32 component files matched byte for byte. The beta passed GitHub checks and installed through Marketplace on Home Assistant 2026.12.3. No real external uploads were tested. Financial values are indicative.
