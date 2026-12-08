import pytest
from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry

DATA = {"protocol":"http","host":"iqm.local","port":8080,"api_version":"v3","username":"u","password":"p","client_id":"web-rest-api","allow_private_certificate":False}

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

async def test_v1_basic(hass, aioclient_mock):
    d = {**DATA, "api_version":"v1"}
    aioclient_mock.get("http://iqm.local:8080", text="hi")
    aioclient_mock.post("http://iqm.local:8080/api/v1/event", text="ok")
    e = MockConfigEntry(domain="iqm", data=d); e.add_to_hass(hass)
    await hass.config_entries.async_setup(e.entry_id); await hass.async_block_till_done()
    await hass.services.async_call("iqm","send_event",{"event_code":"X","device_code":"D"},blocking=True)
    call = aioclient_mock.mock_calls[-1]
    assert call[2]["deviceCode"] == "D" and call[3]["Authorization"].startswith("Basic ")
