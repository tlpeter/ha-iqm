# IQ Messenger voor Home Assistant

Custom integratie die Home Assistant en IQ Messenger in beide richtingen koppelt via de REST API v3:

- **HA → IQM**: events (alarmen) versturen vanuit automations, met camerabeeld, als notify-dienst, en met
  opvolging van alarmen waarop niet gereageerd wordt.
- **IQM → HA**: opdrachten uit IQM-flows en reacties op verstuurde events ontvangen, via ophalen of via een
  subscription (IQM roept HA direct aan).
- **Beheer en monitoring**: configuration items en groepen beheren, integratieservices volgen, diagnostiek.

Inloggen gaat met een bearer-token via `/api/v2/token`. Het token wordt vóór het verlopen vernieuwd
(met de `refresh_token`, of opnieuw inloggen als dat niet lukt).

## Installeren
- **HACS**: voeg deze repository toe als *custom repository* (type Integration) en installeer **IQ Messenger**.
- **Handmatig**: kopieer `custom_components/iqm` naar `/config/custom_components/iqm`.

Herstart HA en ga naar **Instellingen → Apparaten & diensten → Integratie toevoegen → IQ Messenger**.
Vul protocol, host, (optioneel) poort, gebruikersnaam en wachtwoord in. Bij **Verbinding wijzigen** mag je het
wachtwoord leeg laten om het huidige te houden.

Gebruik bij voorkeur een aparte API-gebruiker voor Home Assistant (zie *Let op* hieronder).

Nieuwe versies verschijnen als gewone update in HACS. Na een update is een herstart van HA nodig.

## Instellingen (Configureren)
Via **Instellingen → Apparaten & diensten → IQ Messenger → Configureren**:

| Instelling | Wat het doet |
|---|---|
| Ontvangen via | *Ophalen* (HA vraagt elke paar seconden) of *Subscription* (IQM roept HA aan) |
| Opdrachten uit IQM-flows ontvangen | Berichten die een IQM-flow naar een REST API-configuration item stuurt |
| Reacties op verstuurde events ontvangen | Bijv. een geaccepteerd alarm |
| Ophaalinterval | Alleen bij Ophalen, 2–300 seconden (standaard 5) |
| Escaleren na geen reactie | Minuten tot `iqm_event_unanswered` (0 = uit, standaard 5) |
| Eventcode / devicecode voor notify | Gebruikt door de notify-entity |
| Integratieservices van IQM monitoren | Eén sensor per integratieservice (standaard aan) |

## Van Home Assistant naar IQ Messenger

### Actie `iqm.send_event`

```yaml
action: iqm.send_event
data:
  event_code: MAIL
  device_code: HA-BRIEVENBUS
  priority: "2"
  location_name: Voordeur
  message: "Post! Binnentemperatuur {{ states('sensor.woonkamer_temperatuur') }} °C"
```

Velden: `event_code` (verplicht), `device_code`, `message`, `location_name`, `source`, `category`, `type`,
`phase`, `priority`, `event_id`, `camera_entity`, `camera_url`, `web_url`, `extra` (ruwe JSON-velden),
`config_entry_id` (bij meerdere systemen).

- `device_code` wordt als `configurationItemCode` verstuurd, net als in de IQM API Tool.
- Laat je `event_id` leeg, dan maakt de integratie zelf een id (`ha-…`), zodat reacties van IQM te koppelen zijn.
- Met `response_variable` krijg je de verstuurde body en het antwoord van IQM terug.

Voorbeeld-automation:

```yaml
alias: Brievenbus naar IQ Messenger
triggers:
  - trigger: state
    entity_id: binary_sensor.brievenbus
    from: "off"
    to: "on"
actions:
  - action: iqm.send_event
    data:
      event_code: MAIL
      device_code: HA-BRIEVENBUS
      message: "Er is post"
```

### Camerabeeld meesturen
Geef `camera_entity` mee. Home Assistant maakt een momentopname en stuurt een tijdelijke, onraadbare link mee als
`cameraUrl`, zodat de ontvanger in IQM het beeld kan openen. De link werkt 24 uur via je publieke URL (Nabu Casa of
externe URL); het beeld staat alleen in het geheugen. Met `camera_url` en `web_url` stuur je zelf links mee.

```yaml
action: iqm.send_event
data:
  event_code: DEURBEL
  device_code: HA-VOORDEUR
  message: "Er staat iemand aan de deur"
  camera_entity: camera.voordeur
```

### Notify-entity
Vul bij **Configureren** een *Eventcode voor notify* in (en eventueel een devicecode). Daarna is IQ Messenger een
gewone meldingsdienst, ook in blueprints en alerts. Een titel wordt "Titel: bericht".

```yaml
action: notify.send_message
target:
  entity_id: notify.iq_messenger_...
data:
  title: Wasmachine
  message: Klaar
```

### Terugkoppeling
- Sensor **Laatste event** (`ok` / `error`) met attributen `event_id`, `event_code`, `device_code`, `message`,
  `camera_url`, `http_status`, `error`, `sent_at`.
- HA-event `iqm_event_sent` na elke poging, bruikbaar als trigger (bijvoorbeeld een melding als het mislukt).

### Open alarmen en escalatie
Staan *reacties* aan, dan houdt de sensor **Wacht op reactie** bij welke verstuurde events nog geen reactie van IQM
hebben (lijst in het attribuut `alarms`). Na de ingestelde tijd vuurt de integratie één keer
`iqm_event_unanswered` af. Reacties krijgen het veld `response_seconds`.

```yaml
alias: Niet geaccepteerd, escaleren
triggers:
  - trigger: event
    event_type: iqm_event_unanswered
actions:
  - action: light.turn_on
    target:
      entity_id: light.hal
    data:
      color_name: red
```

## Van IQ Messenger naar Home Assistant

Kies bij **Configureren** hoe:

- **Ophalen**: HA leest elke paar seconden `GET /v3/event` en `GET /v3/event/responses`.
- **Subscription**: IQ Messenger roept HA direct aan. Nodig: Nabu Casa (dan wordt automatisch een cloudhook
  gebruikt) of een publieke externe URL. De integratie maakt de subscription zelf aan via `/v3/subscription`, met
  een eigen HMAC-geheim. Zet je het terug naar Ophalen, of verwijder je de koppeling, dan wordt de subscription
  opgeruimd.

Wat er binnenkomt:

- **Opdrachten**: events die een IQM-flow naar een REST API-configuration item stuurt. Elk bericht wordt het
  HA-event `iqm_event_request` en de entity **Opdracht van IQM**.
- **Reacties**: bijvoorbeeld een geaccepteerd alarm. Elk bericht wordt het HA-event `iqm_event_response` en de
  entity **Reactie van IQM**. Het veld `sent_event_code` laat zien op welk event van HA de reactie hoort.

Velden van `iqm_event_request`: `id`, `timestamp`, `event_code`, `device_code`, `message`, `source`, `category`,
`type`, `phase`, `priority`, `dialback`, `web_url`, `camera_url`, `via` (`poll` of `subscription`), `raw`.
Bij subscription ook `hmac_valid`, `recipient`, `subscriber`.

Velden van `iqm_event_response`: `id`, `timestamp`, `response_code`, `message`, `device_code`, `device_name`,
`sent_event_code`, `sent_message`, `response_seconds`, `via`, `raw`. Bij subscription ook `hmac_valid`,
`recipient`, `subscriber`.

### Voorbeeld: actie in huis vanuit een IQM-flow

```yaml
alias: IQM zet de buitenlamp aan
triggers:
  - trigger: event
    event_type: iqm_event_request
    event_data:
      event_code: LIGHT_ON
actions:
  - action: light.turn_on
    target:
      entity_id: light.buitenlamp
```

### Voorbeeld: IQM-alarm naar je telefoon

```yaml
alias: IQM-alarm naar telefoon
triggers:
  - trigger: event
    event_type: iqm_event_request
    event_data:
      device_code: brievenbus
actions:
  - action: notify.send_message
    target:
      entity_id: notify.telefoon
    data:
      title: "IQM: {{ trigger.event.data.event_code }}"
      message: "{{ trigger.event.data.message }}"
```

Filter in `event_data` op het configuration item (`device_code`) waar je IQM-flow naartoe stuurt.
Test met een echt alarm uit IQM: bij **Uitvoeren** in HA is er geen trigger-event.

### Subscription: beveiliging en controle
- IQ Messenger ondertekent elk bericht met de header `X-HMAC-Signature` (HMAC-SHA256 met het geheim van de
  subscription). Berichten zonder geldige handtekening worden geweigerd (HTTP 401).
- Elk ontvangen bericht staat ruw in het logboek (niveau INFO) en in het attribuut `last_callback_body` van de
  sensor **Subscription**, en wordt afgevuurd als `iqm_subscription_callback`.
- De knop **Subscription testen** laat IQM een testbericht sturen (`POST /v3/subscription/test`).

### Let op
- Uitlezen maakt de wachtrij in IQM leeg, en een API-gebruiker heeft maar één subscription (een bestaande wordt
  omgezet naar HA). Leest een ander systeem, zoals de IQM API Tool, met dezelfde API-gebruiker, gebruik dan een
  aparte API-gebruiker voor Home Assistant.
- Opdrachten die ouder zijn dan 5 minuten (bijvoorbeeld terwijl HA uit stond) worden overgeslagen, zodat een
  herstart geen oude acties in huis start. Timestamps in het IQM-formaat `dd-MM-yyyy HH:mm:ss` worden gelezen in
  de tijdzone van HA.

## Beheer en monitoring

### Configuration items beheren
Maak items in IQ Messenger aan vanuit Home Assistant, bijvoorbeeld direct van een sensor:

```yaml
action: iqm.create_configuration_item
data:
  entity_id: binary_sensor.brievenbus   # code wordt HA-BRIEVENBUS, naam de friendly name
  group: Home Assistant                 # wordt aangemaakt als hij niet bestaat
```

- Type kies je uit de REST API-types (`REST_API_DEVICE_CODE`, `REST_API_EVENT_CODE`, `REST_API_SOURCE`,
  `REST_API_CATEGORY`, `REST_API_TYPE`, `REST_API_PHASE`, `REST_API_PRIORITY`) of typ je zelf; standaard
  `REST_API_DEVICE_CODE`. Bij aanmaken controleert HA het type tegen `/v3/configuration-items/types`; de sensor
  **Itemtypes** toont welke types jouw systeem kent.
- De integratieservice wordt automatisch gekozen (die van bestaande items van hetzelfde type, of de enige REST
  API-service); anders geef je `integration_service_id` op.
- `iqm.update_configuration_item`: naam, code (`new_code`), locatie of dialback wijzigen; lege velden blijven gelijk.
- `iqm.delete_configuration_item`: verwijderen (op code of id).
- `iqm.add_to_group` / `iqm.remove_from_group`: leden toevoegen of weghalen; bestaande leden blijven staan.
- `iqm.list_configuration_items`: lijst opvragen met `response_variable`.

Hiervoor heeft de API-gebruiker beheerrechten op configuration items en groepen nodig.

### Integratieservices monitoren
Elke minuut wordt `GET /v3/integration-services` opgevraagd. Per service komt er een binary sensor:
aan = ingeschakeld (`enabled`). In de attributen staan service-ID, type, host, poort en `heartbeat`.
De API geeft geen live verbindingsstatus, alleen of de service ingeschakeld is. Heeft de API-gebruiker hier geen
rechten voor, dan worden deze sensoren overgeslagen.

### Diagnostiek
Via **Instellingen → Apparaten & diensten → IQ Messenger → ⋮ → Diagnostiek downloaden** krijg je een JSON-bestand
met instellingen, versie, ontvangststatus, subscription, laatste callback, open alarmen en integratieservices.
Gebruikersnaam, wachtwoord, HMAC-geheim, tokens en de webhook-/callback-URL worden weggelaten.

## Entities

| Entity | Wanneer |
|---|---|
| Notify (IQ Messenger) | Altijd |
| Laatste event | Altijd |
| IQ Messenger versie | Als `/v3/version` bereikbaar is |
| Itemtypes | Als `/v3/configuration-items/types` bereikbaar is |
| Opdracht van IQM / Reactie van IQM | Als ontvangen aan staat |
| Ontvangen | Bij Ophalen |
| Subscription + knop Subscription testen | Bij Subscription |
| Wacht op reactie | Als reacties aan staan |
| Service … (per integratieservice) | Als monitoren aan staat en de API-gebruiker rechten heeft |

## Tests
`python -m pytest --asyncio-mode=auto tests` (vereist `pytest-homeassistant-custom-component`).
