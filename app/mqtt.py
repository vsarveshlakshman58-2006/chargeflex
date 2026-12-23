"""MQTT link from the cloud to the station (ESP32), the digital twin and dashboards.

Topics (station id e.g. KOR-01):
  chargeflex/<station>/tokens     retained  full list of valid tokens + 6-digit codes
  chargeflex/<station>/registry   retained  vehicle ids on the approved emergency registry
  chargeflex/<station>/queue      retained  current priority queue with score parts
  chargeflex/<station>/eta        event     ambulance / booked-vehicle ETA updates

Laptop: Mosquitto on localhost:1883, no password.
Cloud:  a hosted broker (e.g. EMQX Serverless) on port 8883 with TLS + username/password.
"""
import json
import logging
import ssl
import time

from . import config

log = logging.getLogger("chargeflex.mqtt")
_client = None
_last_fail = 0.0


def _get():
    global _client, _last_fail
    if not config.MQTT_ENABLED:
        return None
    if _client is None and time.time() - _last_fail > 30:   # don't retry on every request
        try:
            import paho.mqtt.client as mqtt

            c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"chargeflex-cloud-{config.STATION_ID}")
            if config.MQTT_USER:
                c.username_pw_set(config.MQTT_USER, config.MQTT_PASS)
            if config.MQTT_TLS:
                c.tls_set(cert_reqs=ssl.CERT_REQUIRED)
            c.connect(config.MQTT_HOST, config.MQTT_PORT, keepalive=30)
            c.loop_start()   # also reconnects by itself if the link drops
            _client = c
            log.info("MQTT connected to %s:%s", config.MQTT_HOST, config.MQTT_PORT)
        except Exception as e:  # noqa: BLE001
            log.warning("MQTT broker not reachable (%s); continuing without it", e)
            _last_fail = time.time()
            return None
    return _client


def publish(topic_suffix: str, payload: dict, retain: bool = False):
    topic = f"chargeflex/{config.STATION_ID}/{topic_suffix}"
    c = _get()
    if c is None:
        log.debug("[mqtt off] %s %s", topic, json.dumps(payload)[:200])
        return
    c.publish(topic, json.dumps(payload, separators=(",", ":")), qos=1, retain=retain)
