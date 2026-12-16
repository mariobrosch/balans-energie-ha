# Balans Energie voor Home Assistant

![Balans Energie](custom_components/balans_energie/brand/icon.png)

Bekijk de onbalanswaarde voor afname in Home Assistant. De meegeleverde
dashboardkaart toont de actuele waarde, de laatst bekende waarde en de
beschikbare kwartieren uit de laatste 24 uur. Je krijgt 14 entiteiten,
waaronder acht sensoren voor de prijzen en energiehoeveelheden van de
afgelopen 24 uur. Voor deze integratie heb je geen Modbus nodig.

<img src="docs/dashboard.png" width="460" alt="Dashboardkaart met kwartiergrafiek en prijsgegevens over 24 uur">

*Voorbeeld met fictieve waarden. Een leeg kwartier betekent dat er geen waarde beschikbaar is.*

Dit is een onafhankelijke, experimentele integratie. Ze gebruikt de
webomgeving van Balans Energie. Wijzigingen aan de inlogpagina of de
gegevensstructuur kunnen de koppeling onderbreken.

**Gebruik de ruwe onbalanswaarde niet voor kostenberekeningen.** De eenheid,
belastingcomponenten en het verband met je contractprijs zijn nog onbevestigd.

## Installatie

Je hebt Home Assistant 2026.12.1 of nieuwer en een dashboardaccount nodig.

1. Voeg in **Instellingen → Marketplace** de volgende GitHub-repository toe
   als integratie (aangepaste repository)

   `https://github.com/mariobrosch/balans-energie-ha`

2. Installeer **Balans Energie** en herstart Home Assistant.
3. Open **Instellingen → Apparaten en diensten → Integratie toevoegen**.
   Kies **Balans Energie**.
4. Vul je inloggegevens in. Laat het installatie-ID leeg voor automatische
   herkenning. Je kunt het later via **Opnieuw configureren** aanpassen.
5. Voeg via **Dashboard bewerken → Kaart toevoegen** de kaart **Balans Energie**
   toe. Vernieuw de browser als de kaart na een update nog niet zichtbaar is.

Handmatig installeren kan ook. Kopieer de map
`custom_components/balans_energie` naar `config/custom_components/`,
herstart Home Assistant en ga verder bij stap 3.

## Wat de sensoren vertellen

| Sensor | Betekenis |
| --- | --- |
| Onbalans afname | Ruwe waarde van het huidige kwartier, indien beschikbaar |
| Laatst bekende onbalans afname | Meest recente kwartier met een ontvangen waarde |
| Ouderdom prijsgegevens | Hele minuten sinds de bronupdate, anders sinds het begin van het kwartier |
| Kwartieren met onbalanswaarde voor afname | Aantal ingevulde kwartieren in de ontvangen lijst |
| Laatste geslaagde update | Tijdstip van de laatste geslaagde gegevensophaling |
| Verbinding | Of de laatste gegevensophaling lukte |

De integratie haalt elke minuut een lijst op. Direct na een kwartierwissel
kan de actuele waarde ontbreken terwijl de verbinding werkt. De kaart laat
dan een streepje zien. In de grafiek blijven ontbrekende kwartieren leeg.
Controleer de kenmerken `provisional` en `fresh` voor de bronstatus.

Bij meerdere bronnen kun je de prijsbron in de kaarteditor vastzetten.
Met **Automatisch** kun je op de kaart wisselen.

## Privacy en storingen

Home Assistant bewaart de inloggegevens en het eventuele installatie-ID
in de lokale configuratie. Bescherm de configuratie en back-ups.
Sessiecookies blijven in het geheugen. Na sessieverloop probeert de
integratie opnieuw in te loggen. Bij een blijvend inlogprobleem vraagt
Home Assistant om een nieuw wachtwoord. Bij serverproblemen loopt de
wachttijd tussen verzoeken op.

Meld problemen via GitHub Issues met de versies en de gekozen bron.
Verwijder persoonsgegevens, installatie-ID's en inloggegevens uit je melding.

## Prijzen afgelopen 24 uur

Vanaf 0.8.0 haalt de integratie elke vijf minuten de samenvatting van het
dashboard op via dezelfde sessie. Hiervoor is een installatie-ID nodig.
Controleer bij ontbrekende gegevens het ID via **Opnieuw configureren**.
De kwartierwaarden worden apart opgehaald.

De kaart toont de gemiddelde inkoop- en exportprijs, de laagste inkoopprijs,
de hoogste exportprijs en de inkoopprijs van verkochte stroom in €/kWh.
Daarbij staan de ingekochte, geëxporteerde en gematchte kWh. Een streepje
betekent dat een waarde ontbreekt. De drie energiehoeveelheden gaan over
een verschuivend venster en zijn ongeschikt als oplopende meterstanden.
De samenstelling van de prijzen en de regels voor matching zijn onbevestigd.

Schakel **Prijzen afgelopen 24 uur** uit in de kaarteditor om de sectie te verbergen.

## Tests

Installeer voor de Python-tests `requirements-dev.txt` in een aparte
virtuele omgeving en voer `python -B -m unittest discover -s tests` uit.
Open voor de kaarttests `tests/card.html` via een lokale HTTP-server.

## Licentie

De code en het projecticoon vallen onder de [MIT-licentie](LICENSE).
