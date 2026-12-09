"""Constanten voor de IQ Messenger integratie."""

DOMAIN = "iqm"

CONF_PROTOCOL = "protocol"
CONF_CLIENT_ID = "client_id"
CONF_EVENT_PATH = "event_path"
CONF_ALLOW_PRIVATE_CERT = "allow_private_certificate"

DEFAULT_EVENT_PATH = "/api/v3/event"
DEFAULT_CLIENT_ID = "web-rest-api"
DEFAULT_PROTOCOL = "https"

SERVICE_SEND_EVENT = "send_event"
EVENT_SENT = "iqm_event_sent"

ATTR_CONFIG_ENTRY_ID = "config_entry_id"
ATTR_EVENT_CODE = "event_code"
ATTR_DEVICE_CODE = "device_code"
ATTR_SOURCE = "source"
ATTR_CATEGORY = "category"
ATTR_TYPE = "type"
ATTR_PHASE = "phase"
ATTR_PRIORITY = "priority"
ATTR_MESSAGE = "message"
ATTR_EVENT_ID = "event_id"
ATTR_LOCATION_NAME = "location_name"
ATTR_EXTRA = "extra"

SIGNAL_EVENT_RESULT = "iqm_event_result_{}"

