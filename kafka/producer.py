"""Used by CI/CD to publish a deployment-notification event after a deploy succeeds or rolls back.

Usage:
    python producer.py --broker localhost:29092 --event-type DeploymentSucceeded --tenant user1 --version abc123
"""
import argparse
import json
import sys
from datetime import datetime, timezone

from kafka import KafkaProducer


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--broker", default="localhost:29092")
    parser.add_argument("--topic", default="website-events")
    parser.add_argument("--event-type", required=True)
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--version", default="unknown")
    args = parser.parse_args()

    producer = KafkaProducer(
        bootstrap_servers=args.broker.split(","),
        value_serializer=lambda v: json.dumps(v).encode("utf-8"),
        request_timeout_ms=5000,
    )

    payload = {
        "eventType": args.event_type,
        "tenant": args.tenant,
        "version": args.version,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "source": "ci-cd-pipeline",
    }

    try:
        producer.send(args.topic, payload)
        producer.flush(timeout=5)
        print(f"Published: {json.dumps(payload)}")
    except Exception as e:
        print(f"Failed to publish event: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
