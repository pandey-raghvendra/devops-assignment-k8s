import json
import logging
import os
import socket
import time
from datetime import datetime, timezone

from flask import Flask, jsonify
from kafka import KafkaProducer
from kafka.errors import KafkaError

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("website-app")

app = Flask(__name__)

TENANT = os.environ.get("TENANT_NAME", "unknown")
VERSION = os.environ.get("APP_VERSION", "dev")
KAFKA_BROKER = os.environ.get("KAFKA_BROKER", "")
KAFKA_TOPIC = os.environ.get("KAFKA_TOPIC", "website-events")
POD_NAME = os.environ.get("POD_NAME", socket.gethostname())

_producer = None


def get_producer():
    """Lazy Kafka producer so pod readiness doesn't block on broker availability."""
    global _producer
    if _producer is None and KAFKA_BROKER:
        try:
            _producer = KafkaProducer(
                bootstrap_servers=KAFKA_BROKER.split(","),
                value_serializer=lambda v: json.dumps(v).encode("utf-8"),
                request_timeout_ms=3000,
                api_version_auto_timeout_ms=3000,
            )
        except KafkaError as e:
            log.warning("Kafka producer init failed: %s", e)
    return _producer


def publish_event(event_type, extra=None):
    producer = get_producer()
    if not producer:
        log.warning("Kafka broker not configured/reachable, skipping event publish")
        return False
    payload = {
        "eventType": event_type,
        "tenant": TENANT,
        "version": VERSION,
        "pod": POD_NAME,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    if extra:
        payload.update(extra)
    try:
        producer.send(KAFKA_TOPIC, payload)
        producer.flush(timeout=3)
        log.info("Published event: %s", payload)
        return True
    except KafkaError as e:
        log.error("Failed to publish event: %s", e)
        return False


@app.route("/")
def index():
    return jsonify(
        {
            "message": f"Hello from {TENANT}'s website",
            "tenant": TENANT,
            "version": VERSION,
            "pod": POD_NAME,
        }
    )


@app.route("/healthz")
def healthz():
    return jsonify({"status": "ok"}), 200


@app.route("/readyz")
def readyz():
    return jsonify({"status": "not ready"}), 500


@app.route("/load")
def load():
    """Burns CPU for a bit so HPA has something to react to during load tests."""
    start = time.time()
    x = 0
    while time.time() - start < 2:
        x += sum(i * i for i in range(10000))
    return jsonify({"tenant": TENANT, "burned_cpu_seconds": round(time.time() - start, 2)})


# Published at import time so it fires under gunicorn too, not just `python app.py`.
publish_event("WebsiteCreated")

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
