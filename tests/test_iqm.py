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
    if request.node.name != "test_integration_services":
        aioclient_mock.get("http://iqm.local:8080/api/v3/integration-services", status=403)
    if request.node.name != "test_create_item_unlicensed_type":
        aioclient_mock.get("http://iqm.local:8080/api/v3/configuration-items/types", status=403)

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


def test_parse_iqm_time():
    from custom_components.iqm.coordinator import parse_iqm_time
    t = parse_iqm_time("07-12-2026 14:38:45")
    assert t and t.year == 2026 and t.month == 12 and t.day == 7 and t.hour == 14 and t.tzinfo
    assert parse_iqm_time("2026-12-07T14:38:45Z").tzinfo
    assert parse_iqm_time("") is None and parse_iqm_time("onzin") is None


async def test_old_request_in_iqm_format_skipped(hass, aioclient_mock):
    from pytest_homeassistant_custom_component.common import async_capture_events
    base = "http://iqm.local:8080"
    aioclient_mock.post(f"{base}/api/v2/token", json={"access_token": "t", "expires_in": 300})
    aioclient_mock.get(f"{base}/api/v3/event", json=[{"id": "x", "timestamp": "07-12-2020 14:38:45", "eventCode": "DOOR"}])
    reqs = async_capture_events(hass, "iqm_event_request")
    e = MockConfigEntry(domain="iqm", data=DATA, options={"poll_requests": True, "poll_responses": False, "scan_interval": 5})
    e.add_to_hass(hass)
    await hass.config_entries.async_setup(e.entry_id); await hass.async_block_till_done()
    assert reqs == []


async def test_subscription_webhook(hass, aioclient_mock, hass_client_no_auth):
    import hashlib, hmac as hm, json as js
    from unittest.mock import patch
    from homeassistant.setup import async_setup_component
    from pytest_homeassistant_custom_component.common import async_capture_events
    await async_setup_component(hass, "webhook", {})
    base = "http://iqm.local:8080"
    aioclient_mock.post(f"{base}/api/v2/token", json={"access_token": "t", "expires_in": 300})
    aioclient_mock.get(f"{base}/api/v3/subscription", status=404)
    aioclient_mock.post(f"{base}/api/v3/subscription", json={"id": 1, "status": "ACTIVE"})
    aioclient_mock.post(f"{base}/api/v3/subscription/test", json={"statusCode": 200, "message": "OK"})
    e = MockConfigEntry(domain="iqm", data=DATA, options={"receive_mode": "subscription", "poll_requests": True, "poll_responses": True})
    e.add_to_hass(hass)
    with patch("custom_components.iqm.subscription.async_callback_url", return_value="https://hooks.nabu.casa/abc"):
        await hass.config_entries.async_setup(e.entry_id); await hass.async_block_till_done()
    assert e.state.name == "LOADED"
    created = [c for c in aioclient_mock.mock_calls if c[0] == "POST" and str(c[1]).endswith("/api/v3/subscription")]
    assert created and created[0][2]["callbackUrl"] == "https://hooks.nabu.casa/abc"
    assert set(created[0][2]["subscribedServices"]) == {"EVENT_REQUEST", "EVENT_RESPONSE"}
    secret = e.data["hmac_secret"]; assert created[0][2]["hmacSecret"] == secret
    wid = e.data["webhook_id"]

    resps = async_capture_events(hass, "iqm_event_response")
    reqs = async_capture_events(hass, "iqm_event_request")
    raw_cb = async_capture_events(hass, "iqm_subscription_callback")
    client = await hass_client_no_auth()
    body = js.dumps({"recipient": "PUMP-001", "username": "ha", "payload": {"id": "ALM-1", "timestamp": "09-12-2026 19:00:00", "responseCode": "callback", "message": "", "configurationItemResponse": None}, "autogeneratedCode": 5541}).encode()
    sig = hm.new(secret.encode(), body, hashlib.sha256).hexdigest()
    r = await client.post(f"/api/webhook/{wid}", data=body, headers={"X-Signature": f"sha256={sig}", "Content-Type": "application/json"})
    assert r.status == 200
    await hass.async_block_till_done()
    assert len(resps) == 1 and resps[0].data["response_code"] == "callback" and resps[0].data["device_code"] == "PUMP-001"
    assert resps[0].data["hmac_valid"] is True and raw_cb

    # opdracht zonder handtekening: geweigerd
    from homeassistant.util import dt as dt_util
    body2 = js.dumps({"recipient": "HA-THUIS", "payload": {"id": "r", "timestamp": dt_util.now().strftime("%d-%m-%Y %H:%M:%S"), "eventCode": "LIGHT_ON"}}).encode()
    r = await client.post(f"/api/webhook/{wid}", data=body2)
    assert r.status == 401; await hass.async_block_till_done()
    assert reqs == []
    # met X-HMAC-Signature: doorgegeven
    sig2 = hm.new(secret.encode(), body2, hashlib.sha256).hexdigest()
    r = await client.post(f"/api/webhook/{wid}", data=body2, headers={"X-HMAC-Signature": sig2})
    assert r.status == 200; await hass.async_block_till_done()
    assert reqs and reqs[0].data["event_code"] == "LIGHT_ON" and reqs[0].data["device_code"] == "HA-THUIS" and reqs[0].data["hmac_valid"] is True

    # verkeerde handtekening: geweigerd
    r = await client.post(f"/api/webhook/{wid}", data=body, headers={"X-Signature": "sha256=deadbeef"})
    assert r.status == 401; await hass.async_block_till_done()
    assert len(resps) == 1

    states = {s.entity_id: s for s in hass.states.async_all()}
    sub = [s for k, s in states.items() if k.startswith("sensor.") and "callback_url" in s.attributes][0]
    assert sub.attributes["callbacks_received"] == 4 and "PUMP-001" in sub.attributes["last_callback_body"]
    btn = [k for k in states if k.startswith("button.")][0]
    await hass.services.async_call("button", "press", {"entity_id": btn}, blocking=True)
    assert not [k for k in states if k.startswith("binary_sensor.")]  # geen polling-sensor bij subscription
    print(sorted(states))


async def test_switch_back_to_poll_removes_subscription(hass, aioclient_mock):
    base = "http://iqm.local:8080"
    aioclient_mock.post(f"{base}/api/v2/token", json={"access_token": "t", "expires_in": 300})
    aioclient_mock.get(f"{base}/api/v3/subscription", json={"callbackUrl": "https://hooks.nabu.casa/abc", "status": "ACTIVE"})
    aioclient_mock.delete(f"{base}/api/v3/subscription", text="")
    aioclient_mock.get(f"{base}/api/v3/event", json=[])
    data = {**DATA, "webhook_id": "w1", "hmac_secret": "s", "callback_url": "https://hooks.nabu.casa/abc"}
    e = MockConfigEntry(domain="iqm", data=data, options={"receive_mode": "poll", "poll_requests": True})
    e.add_to_hass(hass)
    await hass.config_entries.async_setup(e.entry_id); await hass.async_block_till_done()
    assert any(c[0] == "DELETE" for c in aioclient_mock.mock_calls)
    assert "webhook_id" not in e.data and e.runtime_data.poller is not None


async def test_subscription_webhook_via_cloudhook_mockrequest(hass, aioclient_mock):
    """Nabu Casa levert een MockRequest af (geen .read())."""
    import json as js
    from unittest.mock import patch
    from homeassistant.components import webhook
    from homeassistant.setup import async_setup_component
    from homeassistant.util.aiohttp import MockRequest
    from pytest_homeassistant_custom_component.common import async_capture_events
    await async_setup_component(hass, "webhook", {})
    base = "http://iqm.local:8080"
    aioclient_mock.post(f"{base}/api/v2/token", json={"access_token": "t", "expires_in": 300})
    aioclient_mock.get(f"{base}/api/v3/subscription", status=404)
    aioclient_mock.post(f"{base}/api/v3/subscription", json={"id": 1})
    e = MockConfigEntry(domain="iqm", data=DATA, options={"receive_mode": "subscription", "poll_requests": True, "poll_responses": True})
    e.add_to_hass(hass)
    with patch("custom_components.iqm.subscription.async_callback_url", return_value="https://hooks.nabu.casa/abc"):
        await hass.config_entries.async_setup(e.entry_id); await hass.async_block_till_done()
    resps = async_capture_events(hass, "iqm_event_response")
    body = js.dumps({"recipient": "PUMP-001", "payload": {"id": "A", "responseCode": "callback"}}).encode()
    import hashlib, hmac as hm
    sig = hm.new(e.data["hmac_secret"].encode(), body, hashlib.sha256).hexdigest()
    req = MockRequest(content=body, mock_source="cloud", headers={"Content-Type": "application/json", "X-HMAC-Signature": sig}, method="POST")
    resp = await webhook.async_handle_webhook(hass, e.data["webhook_id"], req)
    await hass.async_block_till_done()
    assert resp.status == 200 and len(resps) == 1
    assert e.runtime_data.subscription.callbacks_received == 1


async def test_reconfigure_keeps_password(hass, aioclient_mock):
    aioclient_mock.post("http://iqm.local:8080/api/v2/token", json={"access_token": "t", "expires_in": 300})
    aioclient_mock.post("http://iqm.local:9090/api/v2/token", json={"access_token": "t", "expires_in": 300})
    aioclient_mock.get("http://iqm.local:9090/api/v3/version", status=404)
    e = MockConfigEntry(domain="iqm", data={**DATA, "webhook_id": "w"}); e.add_to_hass(hass)
    await hass.config_entries.async_setup(e.entry_id); await hass.async_block_till_done()
    r = await e.start_reconfigure_flow(hass)
    new = {k: v for k, v in DATA.items() if k != "password"} | {"port": 9090}
    r = await hass.config_entries.flow.async_configure(r["flow_id"], new)
    assert r["reason"] == "reconfigure_successful"
    assert e.data["password"] == "p" and e.data["port"] == 9090 and e.data["webhook_id"] == "w"
    token_calls = [c for c in aioclient_mock.mock_calls if ":9090/api/v2/token" in str(c[1])]
    assert token_calls[0][2]["password"] == "p"



async def _setup(hass, aioclient_mock, options=None):
    aioclient_mock.post("http://iqm.local:8080/api/v2/token", json={"access_token": "t", "expires_in": 300})
    aioclient_mock.post("http://iqm.local:8080/api/v3/event", text="")
    e = MockConfigEntry(domain="iqm", data=DATA, options=options or {})
    e.add_to_hass(hass)
    await hass.config_entries.async_setup(e.entry_id); await hass.async_block_till_done()
    return e


async def test_camera_snapshot(hass, aioclient_mock, hass_client_no_auth):
    from unittest.mock import patch
    await hass.config.async_update(external_url="https://thuis.ui.nabu.casa")
    e = await _setup(hass, aioclient_mock)
    with patch("custom_components.iqm.snapshot._async_get_image", return_value=("image/jpeg", b"JPEGDATA")):
        r = await hass.services.async_call("iqm", "send_event", {"event_code": "DEUR", "camera_entity": "camera.voordeur", "web_url": "https://x/dash"}, blocking=True, return_response=True)
    url = r["payload"]["cameraUrl"]
    assert url.startswith("https://thuis.ui.nabu.casa/api/iqm/snapshot/") and r["payload"]["webUrl"] == "https://x/dash"
    client = await hass_client_no_auth()
    resp = await client.get(url.replace("https://thuis.ui.nabu.casa", ""))
    assert resp.status == 200 and await resp.read() == b"JPEGDATA"
    resp = await client.get("/api/iqm/snapshot/raden")
    assert resp.status == 404


async def test_notify_entity(hass, aioclient_mock):
    import pytest as _p
    from homeassistant.exceptions import ServiceValidationError
    e = await _setup(hass, aioclient_mock, {"notify_event_code": "MELDING", "notify_device_code": "HA"})
    ent = [s.entity_id for s in hass.states.async_all("notify")][0]
    await hass.services.async_call("notify", "send_message", {"entity_id": ent, "title": "Deur", "message": "open"}, blocking=True)
    sent = aioclient_mock.mock_calls[-1][2]
    assert sent["eventCode"] == "MELDING" and sent["configurationItemCode"] == "HA" and sent["message"] == "Deur: open"


async def test_notify_without_code(hass, aioclient_mock):
    from homeassistant.exceptions import ServiceValidationError
    await _setup(hass, aioclient_mock)
    ent = [s.entity_id for s in hass.states.async_all("notify")][0]
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call("notify", "send_message", {"entity_id": ent, "message": "x"}, blocking=True)


async def test_open_alarms_and_escalation(hass, aioclient_mock):
    from datetime import timedelta
    from pytest_homeassistant_custom_component.common import async_capture_events
    from custom_components.iqm.coordinator import dispatch_response
    aioclient_mock.get("http://iqm.local:8080/api/v3/event/responses", json=[])
    e = await _setup(hass, aioclient_mock, {"poll_responses": True, "response_timeout": 5})
    unanswered = async_capture_events(hass, "iqm_event_unanswered")
    resps = async_capture_events(hass, "iqm_event_response")
    await hass.services.async_call("iqm", "send_event", {"event_code": "A", "event_id": "id-a"}, blocking=True)
    await hass.services.async_call("iqm", "send_event", {"event_code": "B", "event_id": "id-b"}, blocking=True)
    await hass.async_block_till_done()
    sensor = [s for s in hass.states.async_all("sensor") if "alarms" in s.attributes][0]
    assert sensor.state == "2"
    tracker = e.runtime_data.tracker
    tracker.items["id-a"]["sent_at"] -= timedelta(minutes=6)
    tracker.check_now(); tracker.check_now()
    await hass.async_block_till_done()
    assert len(unanswered) == 1 and unanswered[0].data["event_code"] == "A"
    dispatch_response(hass, e.entry_id, {"id": "id-b", "responseCode": "ACCEPTED"}, e.runtime_data.client.sent)
    await hass.async_block_till_done()
    assert resps[-1].data["sent_event_code"] == "B" and "response_seconds" in resps[-1].data
    sensor = hass.states.get(sensor.entity_id)
    assert sensor.state == "1" and sensor.attributes["escalated"] == 1


async def test_integration_services(hass, aioclient_mock):
    aioclient_mock.get("http://iqm.local:8080/api/v3/integration-services", json=[
        {"id": 1, "serviceId": "API01", "name": "REST API", "type": "REST_API", "host": "h", "heartbeat": True, "enabled": True, "port": 443},
        {"id": 2, "serviceId": "ESPA", "name": "ESPA 4.4.4", "type": "ESPA", "enabled": False},
    ])
    await _setup(hass, aioclient_mock)
    sv = {s.attributes.get("service_id"): s for s in hass.states.async_all("binary_sensor") if s.attributes.get("service_id")}
    assert sv["API01"].state == "on" and sv["ESPA"].state == "off" and sv["API01"].attributes["heartbeat"] is True


async def test_create_item_from_entity_with_new_group(hass, aioclient_mock):
    B = "http://iqm.local:8080/api/v3"
    aioclient_mock.get(f"{B}/configuration-items?type=REST_API_DEVICE_CODE", json=[{"id": 5, "code": "BESTAAND", "type": "REST_API_DEVICE_CODE", "integrationServiceId": 7}])
    aioclient_mock.post(f"{B}/configuration-items", json={"id": 9, "code": "HA-BRIEVENBUS-VOORDEUR"})
    aioclient_mock.get(f"{B}/configuration-groups", json=[])
    aioclient_mock.post(f"{B}/configuration-groups", json={"id": 3, "name": "Home Assistant"})
    e = await _setup(hass, aioclient_mock)
    hass.states.async_set("binary_sensor.brievenbus_voordeur", "off", {"friendly_name": "Brievenbus voordeur"})
    r = await hass.services.async_call("iqm", "create_configuration_item", {"entity_id": "binary_sensor.brievenbus_voordeur", "group": "Home Assistant"}, blocking=True, return_response=True)
    posts = [c for c in aioclient_mock.mock_calls if c[0] == "POST" and "/configuration" in str(c[1])]
    assert posts[0][2] == {"code": "HA-BRIEVENBUS-VOORDEUR", "name": "Brievenbus voordeur", "type": "REST_API_DEVICE_CODE", "integrationServiceId": 7}
    assert posts[1][2]["configurationItemIds"] == [9] and posts[1][2]["type"] == "COMMON"
    assert r["item"]["id"] == 9


async def test_add_to_group_keeps_existing_members(hass, aioclient_mock):
    B = "http://iqm.local:8080/api/v3"
    aioclient_mock.get(f"{B}/configuration-groups", json=[{"id": 3, "name": "Thuis", "description": "d", "configurationItems": [{"id": 1}, {"id": 2}]}])
    aioclient_mock.get(f"{B}/configuration-items", json=[{"id": 9, "code": "HA-X", "type": "REST_API_DEVICE_CODE"}])
    aioclient_mock.put(f"{B}/configuration-groups/3", json={"id": 3})
    await _setup(hass, aioclient_mock)
    await hass.services.async_call("iqm", "add_to_group", {"group": "thuis", "codes": ["HA-X"]}, blocking=True)
    put = [c for c in aioclient_mock.mock_calls if c[0] == "PUT"][0]
    assert put[2] == {"name": "Thuis", "description": "d", "configurationItemIds": [1, 2, 9]}


async def test_update_and_delete_item(hass, aioclient_mock):
    B = "http://iqm.local:8080/api/v3"
    aioclient_mock.get(f"{B}/configuration-items", json=[{"id": 9, "code": "HA-X", "name": "Oud", "locationId": 4, "dialback": "123"}])
    aioclient_mock.put(f"{B}/configuration-items/9", json={"id": 9, "name": "Nieuw"})
    aioclient_mock.delete(f"{B}/configuration-items/9", text="ok")
    await _setup(hass, aioclient_mock)
    await hass.services.async_call("iqm", "update_configuration_item", {"code": "ha-x", "name": "Nieuw"}, blocking=True)
    put = [c for c in aioclient_mock.mock_calls if c[0] == "PUT"][0]
    assert put[2]["name"] == "Nieuw" and put[2]["locationId"] == 4 and put[2]["dialback"] == "123" and put[2]["code"] == "HA-X"
    await hass.services.async_call("iqm", "delete_configuration_item", {"code": "HA-X"}, blocking=True)
    assert any(c[0] == "DELETE" for c in aioclient_mock.mock_calls)
    r = await hass.services.async_call("iqm", "list_configuration_items", {}, blocking=True, return_response=True)
    assert r["items"][0]["code"] == "HA-X"


async def test_diagnostics_redacted(hass, aioclient_mock):
    from custom_components.iqm.diagnostics import async_get_config_entry_diagnostics
    e = await _setup(hass, aioclient_mock)
    d = await async_get_config_entry_diagnostics(hass, e)
    text = str(d)
    assert "'p'" not in text and d["entry"]["data"]["password"] == "**REDACTED**" and d["entry"]["data"]["username"] == "**REDACTED**"


async def test_create_item_unlicensed_type(hass, aioclient_mock):
    from homeassistant.exceptions import ServiceValidationError
    aioclient_mock.get("http://iqm.local:8080/api/v3/configuration-items/types", json=["REST_API_DEVICE_CODE", "REST_API_EVENT_CODE"])
    e = await _setup(hass, aioclient_mock)
    assert e.runtime_data.item_types == ["REST_API_DEVICE_CODE", "REST_API_EVENT_CODE"]
    types_sensor = [s for s in hass.states.async_all("sensor") if s.attributes.get("types")][0]
    assert types_sensor.state == "2"
    with pytest.raises(ServiceValidationError, match="REST_API_EVENT_CODE"):
        await hass.services.async_call("iqm", "create_configuration_item", {"code": "X", "name": "X", "type": "ESPA_DEVICE"}, blocking=True)
