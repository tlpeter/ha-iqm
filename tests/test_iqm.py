import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry


@pytest.fixture(autouse=True)
def no_version(request, aioclient_mock):
    if request.node.name != "test_receive_requests_and_responses":
        aioclient_mock.get("http://iqm.local:8080/api/v3/version", status=404)

DATA = {"protocol":"http","host":"iqm.local","port":8080,"username":"u","password":"p","client_id":"web-rest-api","allow_private_certificate":False}

async def test_flow_and_send(hass: HomeAssistant, aioclient_mock):
    aioclient_mock.post("http://iqm.local:8080/api/v2/token", json={"access_token":"t","expires_in":300})
    aioclient_mock.post("http://iqm.local:8080/api/v3/event", text='{"ok":1}')
    r = await hass.config_entries.flow.async_init("iqm", context={"source": config_entries.SOURCE_USER})
    assert r["type"] is FlowResultType.FORM
    r = await hass.config_entries.flow.async_configure(r["flow_id"], DATA)
    assert r["type"] is FlowResultType.CREATE_ENTRY, r
    await hass.async_block_till_done()
    resp = await hass.services.async_call("iqm","send_event",{"event_code":"MAIL","device_code":"HA-BB","message":"hoi"},blocking=True,return_response=True)
    assert resp["ok"] and resp["payload"]["configurationItemCode"] == "HA-BB" and "deviceCode" not in resp["payload"]
    st = [s for s in hass.states.async_all("sensor")]
    assert st and st[0].state == "ok", st
    print(st[0].entity_id, resp["payload"])

async def test_bad_auth(hass, aioclient_mock):
    aioclient_mock.post("http://iqm.local:8080/api/v2/token", status=401)
    r = await hass.config_entries.flow.async_init("iqm", context={"source": config_entries.SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], DATA)
    assert r["errors"] == {"base":"invalid_auth"}

async def test_event_error(hass, aioclient_mock):
    aioclient_mock.post("http://iqm.local:8080/api/v2/token", json={"access_token":"t","expires_in":300})
    aioclient_mock.post("http://iqm.local:8080/api/v3/event", status=400, text="bad code")
    e = MockConfigEntry(domain="iqm", data=DATA); e.add_to_hass(hass)
    await hass.config_entries.async_setup(e.entry_id); await hass.async_block_till_done()
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("iqm","send_event",{"event_code":"X"},blocking=True)
    assert hass.states.async_all("sensor")[0].state == "error"

async def test_token_refresh(hass, aioclient_mock):
    aioclient_mock.post("http://iqm.local:8080/api/v2/token", json={"access_token":"t1","expires_in":300,"refresh_token":"r1","refresh_expires_in":1800})
    aioclient_mock.post("http://iqm.local:8080/api/v3/event", text="ok")
    e = MockConfigEntry(domain="iqm", data=DATA); e.add_to_hass(hass)
    await hass.config_entries.async_setup(e.entry_id); await hass.async_block_till_done()
    e.runtime_data.client._token_expires = 0  # token verlopen
    await hass.services.async_call("iqm","send_event",{"event_code":"X","device_code":"D"},blocking=True)
    token_calls = [c for c in aioclient_mock.mock_calls if str(c[1]).endswith("/token")]
    assert token_calls[-1][2]["grant_type"] == "refresh_token" and token_calls[-1][2]["refresh_token"] == "r1"
    ev = aioclient_mock.mock_calls[-1]
    assert ev[2]["configurationItemCode"] == "D" and ev[3]["Authorization"] == "Bearer t1"


async def test_receive_requests_and_responses(hass, aioclient_mock):
    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import async_capture_events
    base = "http://iqm.local:8080"
    aioclient_mock.post(f"{base}/api/v2/token", json={"access_token": "t", "expires_in": 300})
    aioclient_mock.get(f"{base}/api/v3/version", json={"application": "21.0.0", "api": "3"})
    aioclient_mock.post(f"{base}/api/v3/event", text="")
    now = dt_util.utcnow().isoformat()
    aioclient_mock.get(f"{base}/api/v3/event", json=[
        {"id": "r1", "timestamp": now, "eventCode": "LIGHT_ON", "configurationItemCode": "HA", "message": "Lamp aan"},
        {"id": "old", "timestamp": "2020-01-01T00:00:00Z", "eventCode": "DOOR_OPEN"},
    ])
    aioclient_mock.get(f"{base}/api/v3/event/responses", json=[
        {"id": "ha-1", "timestamp": now, "responseCode": "ACCEPTED", "message": "Jan", "configurationItem": {"code": "HA-BB", "name": "Brievenbus"}},
    ])
    reqs = async_capture_events(hass, "iqm_event_request")
    resps = async_capture_events(hass, "iqm_event_response")
    e = MockConfigEntry(domain="iqm", data=DATA, options={"poll_requests": True, "poll_responses": True, "scan_interval": 5})
    e.add_to_hass(hass)
    await hass.config_entries.async_setup(e.entry_id); await hass.async_block_till_done()
    assert e.state.name == "LOADED"
    # Opdracht met event-ID koppelen: eerst iets versturen met id ha-1
    await hass.services.async_call("iqm", "send_event", {"event_code": "MAIL", "event_id": "ha-1"}, blocking=True)
    await e.runtime_data.poller.async_refresh(); await hass.async_block_till_done()
    assert [r.data["event_code"] for r in reqs] == ["LIGHT_ON"]          # oude overgeslagen, geen dubbele
    assert len(resps) == 1 and resps[0].data["response_code"] == "ACCEPTED"
    from custom_components.iqm.coordinator import normalize_response
    linked = normalize_response({"id": "ha-1", "responseCode": "ACCEPTED"}, e.runtime_data.client.sent)
    assert linked["sent_event_code"] == "MAIL"
    ids = {s.entity_id: s for s in hass.states.async_all()}
    ev = [s for k, s in ids.items() if k.startswith("event.")]
    assert len(ev) == 2, ids.keys()
    req_state = next(s for s in ev if s.attributes.get("event_code"))
    assert req_state.attributes["event_type"] == "request" and req_state.attributes["device_code"] == "HA"
    conn = [s for k, s in ids.items() if k.startswith("binary_sensor.")][0]
    assert conn.state == "on"
    ver = [s for k, s in ids.items() if k.startswith("sensor.") and s.state == "21.0.0"]
    assert ver
    print(sorted(ids))


async def test_auto_event_id(hass, aioclient_mock):
    aioclient_mock.post("http://iqm.local:8080/api/v2/token", json={"access_token": "t", "expires_in": 300})
    aioclient_mock.post("http://iqm.local:8080/api/v3/event", text="")
    e = MockConfigEntry(domain="iqm", data=DATA); e.add_to_hass(hass)
    await hass.config_entries.async_setup(e.entry_id); await hass.async_block_till_done()
    r = await hass.services.async_call("iqm", "send_event", {"event_code": "X"}, blocking=True, return_response=True)
    assert r["payload"]["id"].startswith("ha-")
    # geen polling-entities zonder opties
    assert not [s for s in hass.states.async_all() if s.entity_id.startswith(("event.", "binary_sensor."))]
