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

# IQM → HA (ophalen uit de wachtrijen van API v3)
CONF_POLL_REQUESTS = "poll_requests"
CONF_POLL_RESPONSES = "poll_responses"
CONF_SCAN_INTERVAL = "scan_interval"
DEFAULT_SCAN_INTERVAL = 5

EVENT_REQUEST = "iqm_event_request"
EVENT_RESPONSE = "iqm_event_response"
SIGNAL_REQUEST = "iqm_request_{}"
SIGNAL_RESPONSE = "iqm_response_{}"

# Ontvangen via subscription (push)
CONF_RECEIVE_MODE = "receive_mode"
MODE_POLL = "poll"
MODE_SUBSCRIPTION = "subscription"
CONF_WEBHOOK_ID = "webhook_id"
CONF_HMAC_SECRET = "hmac_secret"
CONF_CALLBACK_URL = "callback_url"
EVENT_CALLBACK = "iqm_subscription_callback"
SIGNAL_SUBSCRIPTION = "iqm_subscription_{}"

# Uitbreidingen 0.5.0
ATTR_CAMERA_ENTITY = "camera_entity"
ATTR_CAMERA_URL = "camera_url"
ATTR_WEB_URL = "web_url"

CONF_NOTIFY_EVENT_CODE = "notify_event_code"
CONF_NOTIFY_DEVICE_CODE = "notify_device_code"
CONF_RESPONSE_TIMEOUT = "response_timeout"
DEFAULT_RESPONSE_TIMEOUT = 5
CONF_MONITOR_SERVICES = "monitor_services"

EVENT_UNANSWERED = "iqm_event_unanswered"
SIGNAL_OPEN_ALARMS = "iqm_open_alarms_{}"
