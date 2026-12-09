# IQ Messenger voor Home Assistant

Custom integratie die vanuit automations events (alarmen) naar IQ Messenger stuurt via de REST API.
Gebruikt de REST API v3 met een bearer-token via `/api/v2/token`. Het token wordt vóór het verlopen vernieuwd
(met de `refresh_token`, of opnieuw inloggen als dat niet lukt).

## Installeren
- **HACS**: voeg deze repository toe als *custom repository* (type Integration) en installeer **IQ Messenger**.
- **Handmatig**: kopieer `custom_components/iqm` naar `/config/custom_components/iqm`.

Herstart HA en ga naar **Instellingen → Apparaten & diensten → Integratie toevoegen → IQ Messenger**.

## Actie `iqm.send_event`

```yaml
action: iqm.send_event
data:
  event_code: MAIL
  device_code: HA-BRIEVENBUS
  priority: "2"
  location_name: Voordeur
  message: "Post! Binnentemperatuur {{ states('sensor.woonkamer_temperatuur') }} °C"
```

Laat je `event_id` leeg, dan maakt de integratie zelf een id (`ha-…`), zodat reacties van IQM te koppelen zijn.

Velden: `event_code` (verplicht), `device_code`, `source`, `category`, `type`, `phase`, `priority`,
`message`, `location_name`, `event_id`, `extra` (ruwe JSON-velden), `config_entry_id` (bij meerdere systemen).
`device_code` wordt als `configurationItemCode` verstuurd, net als in de IQM API Tool.

### Voorbeeld-automation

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

Met `response_variable` krijg je de verstuurde body en het antwoord van IQM terug.

## Terugkoppeling
- Sensor **Laatste event** (`ok` / `error`) met attributen `event_code`, `http_status`, `error`, `sent_at`.
- HA-event `iqm_event_sent` na elke poging, bruikbaar als trigger (bijvoorbeeld een melding als het mislukt).

## Van IQ Messenger naar Home Assistant

Zet dit aan via **Instellingen → Apparaten & diensten → IQ Messenger → Configureren**. Kies eerst hoe:

- **Ophalen**: HA leest elke paar seconden de wachtrijen van API v3.
- **Subscription**: IQ Messenger roept HA direct aan. Nodig: Nabu Casa (dan wordt automatisch een cloudhook
  gebruikt) of een publieke externe URL. De integratie maakt de subscription zelf aan via `/v3/subscription`,
  met een eigen HMAC-geheim. Een API-gebruiker heeft maar één subscription: een bestaande wordt omgezet naar HA.
  Zet je het later terug naar Ophalen, of verwijder je de koppeling, dan wordt de subscription opgeruimd.

Daarna kies je wat je wilt ontvangen:

- **Opdrachten uit IQM-flows ontvangen**: leest `GET /v3/event`. Dat zijn events die een IQM-flow naar een
  REST API-configuration item stuurt. Elk bericht wordt het HA-event `iqm_event_request` en de entity
  **Opdracht van IQM**.
- **Reacties op verstuurde events ontvangen**: leest `GET /v3/event/responses`, bijvoorbeeld een geaccepteerd alarm.
  Elk bericht wordt het HA-event `iqm_event_response` en de entity **Reactie van IQM**. Het veld
  `sent_event_code` laat zien op welk event van HA de reactie hoort (via het event-ID).

Daarbij komen diagnostische entities: **IQ Messenger versie**, en bij Ophalen **Ontvangen** (lukt het ophalen),
bij Subscription de sensor **Subscription** (status, callback-URL, laatst ontvangen bericht) en de knop
**Subscription testen** (`POST /v3/subscription/test`).

### Subscription: HMAC en het ruwe bericht
Het exacte callback-formaat en de naam van de HMAC-header zijn niet gedocumenteerd in de OpenAPI-spec. Daarom:
- Elk ontvangen bericht staat ruw in het logboek (niveau INFO) en in het attribuut `last_callback_body` van de
  sensor **Subscription**, en wordt afgevuurd als `iqm_subscription_callback`.
- De integratie zoekt headers met `signature` of `hmac` in de naam en controleert HMAC-SHA256 (hex of base64,
  met of zonder `sha256=`). Klopt een handtekening niet, dan wordt het bericht geweigerd (HTTP 401).
  Zonder handtekening-header wordt het geaccepteerd met `hmac_valid: null`.
- Wil je alleen ondertekende opdrachten uitvoeren, voeg dan aan je automation de voorwaarde
  `{{ trigger.event.data.hmac_valid == true }}` toe.
- Timestamps in het IQM-formaat `dd-MM-yyyy HH:mm:ss` worden gelezen in de tijdzone van HA.

Let op:
- Uitlezen maakt de wachtrij in IQM leeg. Leest een ander systeem met dezelfde API-gebruiker ook deze
  wachtrijen, gebruik dan een aparte API-gebruiker voor Home Assistant.
- Opdrachten die ouder zijn dan 5 minuten (bijvoorbeeld terwijl HA uit stond) worden overgeslagen, zodat een
  herstart geen oude acties in huis start.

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

### Voorbeeld: melding als een alarm geaccepteerd is

```yaml
alias: Brievenbus-alarm geaccepteerd
triggers:
  - trigger: event
    event_type: iqm_event_response
    event_data:
      sent_event_code: MAIL
actions:
  - action: notify.mobile_app_telefoon
    data:
      message: "IQM: {{ trigger.event.data.response_code }} {{ trigger.event.data.message }}"
```

Velden van `iqm_event_request`: `id`, `timestamp`, `event_code`, `device_code`, `message`, `source`, `category`,
`type`, `phase`, `priority`, `dialback`, `web_url`, `camera_url`, `raw`.
Velden van `iqm_event_response`: `id`, `timestamp`, `response_code`, `message`, `device_code`, `device_name`,
`sent_event_code`, `sent_message`, `raw`.

## Tests
`python -m pytest --asyncio-mode=auto tests` (vereist `pytest-homeassistant-custom-component`).
