"""Standalone consumer to verify WebsiteCreated / deployment events on the 'website-events' topic.

Usage:
    pip install kafka-python-ng
    python consumer.py --broker localhost:29092 --topic website-events
"""
import argparse
import json

from kafka import KafkaConsumer


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--broker", default="localhost:29092")
    parser.add_argument("--topic", default="website-events")
    parser.add_argument("--group", default="verify-consumer")
    args = parser.parse_args()

    consumer = KafkaConsumer(
        args.topic,
        bootstrap_servers=args.broker.split(","),
        group_id=args.group,
        auto_offset_reset="earliest",
        value_deserializer=lambda v: json.loads(v.decode("utf-8")),
    )

    print(f"Listening on topic '{args.topic}' at {args.broker} ... (Ctrl+C to stop)")
    for message in consumer:
        print(f"[{message.partition}:{message.offset}] {json.dumps(message.value, indent=2)}")


if __name__ == "__main__":
    main()
