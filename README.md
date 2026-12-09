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

## Tests
`python -m pytest --asyncio-mode=auto tests` (vereist `pytest-homeassistant-custom-component`).
