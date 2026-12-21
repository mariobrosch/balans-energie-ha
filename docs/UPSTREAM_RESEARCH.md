# Onderzoek 21 december 2026

Basis d721c23d0fbd7737db78068a82a5c3af745fe69d, main, 0.11.0. Geen AGENTS.md in doelrepo, geen andere remote heads of pull refs. HACS/default 16651 open. Oude 0779346 boom met lokale wijzigingen en lokale publicatiecheckout 5a4ab3b ongemoeid. Aparte worktree feature/marktvalidatie. Baseline 35 Python-tests plus Chromium kaart en editor geslaagd.

| Project en onderzochte commit | Onderscheid | Besluit |
|---|---|---|
| balans-energie-ha d721c23 | Eén sessie, ruwe import, Tenergy, EPEX, kaart en Energy-schatting | Bestaande statistieken behouden |
| [BEVCC](https://github.com/Freekers/BEVCC/tree/80acb489ade9e3b5ce7ee073be85bdab58bea5d8) | aFRR, plannen, vijf minuten overloop en laadlogica | MIT © 2026 Freekers. Zelfstandig implementeren zonder overloop of aansturing |
| [BE Dashboard](https://github.com/DonDerOp/BEdashboard/tree/4c6c58e43335006e3a0bbbcf4fe4848ecc507ead) | Browser, vergelijkingen, verlies als deel van het resultaat tegen gemiddelde inkoop | Verlies niet dubbel aftrekken |
| [BE Mijnbatterij](https://github.com/paqpaqpaq/be_mijnbatterij/tree/08b09a06d8539454a2403c0110ca0fbe78251fde) | Lokale kwartierhistorie, herstel, kwaliteit, heartbeat en verzending | Proefstand doet ook netwerkverzoeken. Eigen proefberekening moet offline blijven |

Geen hergebruiklicentie aangetroffen in de laatste twee bronbomen of headers. Geen upstreamcode overgenomen.

## Metingen en grenzen

Productie hostnetwerk /opt/server/homeassistant, Test eigen Docker-netwerk en ~/homeassistant-dev/config. Eén ingeschakelde Balans-entry per omgeving met opgeslagen login. Test 0.9.2 met installatieveld, 14 unieke entiteiten, geen Energy-koppeling. Productie 22 Balans-entiteiten en 14 BE Mijnbatterij, 36 unieke IDs. Identiteit Balans is entry_id plus underscore en description.key. Energy gebruikt sensor.generic_balans_energie_dashboard_effective_import_price_estimate en de exportvariant. Geen Recorder-migratie. Solarman en SolarEdge Modbus Multi geïnstalleerd. Meetpunten en richting nog te controleren.

BE Mijnbatterij 1.4.2 verzenden aan, proef uit, salderen en aFRR aan. Lokale sent en def voor 17–19 december, geen registratie voor 20 december. Gebruiker bevestigt userscript uit. Geen externe schrijfproef. Referentieclient gebruikt bearer en /api/me, /api/live, /api/results/daily en /api/results/monthly. Rechten, zichtbaarheid en correcties nog te bevestigen.

| Bron | Betekenis en interval | Eenheid en tariefstatus |
|---|---|---|
| /customer/current-prices/api/ prices[].values | 105 kwartieren, start inclusief, end exclusief UTC-ms. 16 onbalans_import, 12 onbalans_export, 10 day_ahead_import gevuld | Ruw, schaal en btw/EB/opslag onbevestigd |
| afrrDiscovery, afrrAvailable | 105 lege directions, complete tot observedUntil. Geen actieve aFRR of bevestigde afrr_import/export of day_ahead_afrr_import | Richting, geen vergoeding |
| dayAheadPlans | 10 importplannen met start/end en quantityW, geen unavailable windows | W gepland, geen gemeten energie |
| /customer/price-summary/api/?installation=… | Acht velden met bekende installatie. Login zonder expliciete ID gaf lege lokale samenvatting | 24 uur, kWh en weergegeven EUR/kWh, tariefcomponenten onbekend |
| Tenergy actualimbalanceprices | PRICES_TAKE/FEED per minuut, bestaande poll 300 s | EUR/MWh gedeeld door 1000, indicatief zonder contractcorrectie |
| Energy-Charts /price bzn NL | Spot per kwartier, poll 900 s | EUR/MWh naar EUR/kWh, Energy-Charts.info / Bundesnetzagentur SMARD.de CC BY 4.0 |
| [TenneT Settlement prices](https://developer.tennet.eu/specs/) | Markt per verrekeninterval. API-toegang en revisies te controleren | Geen vervanging voor contract of aFRR |

Historische current-prices met start/end in ms voor 20 december gaf HTTP 400. Geen conclusie over oorzaak van ontbrekende dag. Onderzoek /customer/current-history/api/ en /customer/{installatie}/results-v2-api/ apart. Geen factuur of tariefblad beschikbaar. De opgegeven −9,91 en +10,72 gebruiken verschillende componenten. Vergelijk pas na gelijkzetten van periode, voorraad, referentie en dekking. Dashboardvergelijking en drie volledige dagen nog open.

## Vervolgcontrole en migratie

De results-v2-api met interval day en include_vat en include_delivery_cost beide op 1 reproduceerde de opgegeven dashboardweergave. Drie dagtotalen sluiten na afronding aan bij energie maal gemiddelde prijs. Voor de ontbrekende dag antwoordde deze API met period_not_available. Dit zegt niets over volledigheid van afzonderlijke batterijmetingen. De aparte installatiecontrole gebruikt uitsluitend directe links in /customer/ en slaat /customer/account/ over. Bij meerdere kandidaten handmatig selecteren.

Bij een live kwartierwissel liep afrrDiscovery voor op prices. Aanwezigheid van een prijsregel is daarom geen eis voor marktsignalen. De huidige implementatie gebruikt de momentopname opnieuw bij iedere poll. Eerdere prijsversies worden niet gearchiveerd. Een operationele TenneT-reconciliatie en bevestiging van positieve activaties ontbreken.

1. Test nieuwe versie in de afgescheiden testomgeving. Leg vooraf huidige versies en configuratie vast. Controleer login, herauthenticatie, kaart, ID-behoud en statistieken.
2. Vergelijk minimaal drie volledige dagen met P1, PV, batterijmeters en de provider. Controleer tijdzones, verlies, voorraad en beide aFRR-richtingen. Controleer echte contractcomponenten voordat kosten als vastgesteld worden gebruikt.
3. Valideer de exacte branch met hassfest en HACS. Controleer PR 16651. Geen push, tag of release zonder akkoord.
4. Maak vlak voor migratie een herstelbare HA-back-up inclusief config entries, dashboards, registry en Recorder. Bewaar de huidige integratiemap en controleer herstelbaarheid.
5. Upgrade alleen na akkoord. Controleer na herstart bestaande Energy-verwijzingen, geen tweede schrijver en geen sturing. Eventuele nieuwe synchronisatie eerst offline en pas na aparte overdracht inschakelen.
6. Bij fouten terug naar de opgeslagen integratiemap 0.11.0 voor productie of 0.9.2 voor Test. Herstart, vernieuw de browsercache en verifieer dezelfde entiteiten en statistieken. Herstel alleen gewijzigde instellingen uit de back-up. Laat Recorder en reeds gepubliceerde dagen intact.

## Testversie 0.12.0b5

De eerdere vermelding over ontbrekende archivering geldt voor de eerste implementatie. De testversie bewaart inmiddels 90 dagen afgeronde observaties per installatie. Het archief bewaart de laatste versie met revisieteller. Een herstart mag geen dubbele kwartieren maken. Ontbrekende, onvolledige of oudere signalen corrigeren geen afgesloten observatie. De lokale opslag bevat geen wachtwoorden, opdrachten of cookies.

De maand- en jaarresultaten geven geen bewijs van een positieve aFRR-activatie. In het onderzochte dagdetail zijn de velden afrr_import_kwh en afrr_export_kwh nul. ControlDirections kan wel gevuld zijn terwijl directions leeg is en geen afrrEventIsps gemeld worden. Een stuurrichting is daarom onvoldoende bewijs. De historische prijsaanvraag gaf ook bij een kort interval buiten het actuele venster een melding over maximaal 27 uur. Gebruik voor oudere dagen day_detail.intervals van results-v2-api.

Voor de TenneT-controle worden alleen de regels met market gelijk aan imbalance vergeleken. PRICE_SHORTAGE hoort bij purchases en PRICE_SURPLUS bij sales. Omrekening EUR/MWh naar EUR/kWh door deling door 1000. Gebruik een tweede Balans-weergave met beide tariefopties uit. Vereis overeenkomende datum, eenheden, tijdstippen en volledige kwartierindeling. Op de drie gecontroleerde dagen kwamen 118, 108 en 93 prijzen overeen binnen 0,000001 EUR/kWh. De automatische controle behandelt alleen de laatste verwerkte dag en herhaalt die zolang deze de laatste is. Er is geen automatische herberekening van oudere dagen.

Validatie in HA Test met de bestaande dashboardkaart en eigen login. De dashboardweergave is ook met Recorder-waarden in Chromium getest op 280, 320, 390 en 760 px. De bestaande Energy-formules blijven indicatief. De lokale proefberekening vereist expliciete beginvoorraad, rendementen, AC-stromen en tarieven. Bij onvolledige dekking stopt zij. Geen automatische reconstructie uit gemengde kwartieren of externe publicatie. Voor een eventuele overdracht eerst schrijfcontract, rechten, idempotentie, correctieregels en privacy bevestigen, daarna in mocks testen. De bestaande schrijver pas na akkoord wijzigen.
