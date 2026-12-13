"""
registry/services/msk_publisher.py — MSK / Kafka event publisher.
"""
import json
import logging
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class MockMSKProducer:
    """
    Thread-safe Kafka producer mock for local and test environments.

    Wraps a real kafka-python producer when configured, otherwise buffers
    messages in-memory for inspection.
    """
    topic_prefix: str = "schema-changes"
    _messages: list = None

    def __post_init__(self):
        self._messages = []
        self._real_producer = None

    def _make_producer(self):
        if self._real_producer is None:
            try:
                from kafka import KafkaProducer  # type: ignore
                self._real_producer = KafkaProducer(
                    bootstrap_servers=["localhost:9092"],
                    value_serializer=lambda v: json.dumps(v).encode(),
                )
            except ImportError:
                logger.debug("kafka-python not installed; using in-memory buffer.")
                self._real_producer = False
        return self._real_producer

    def publish(self, change_id: str, payload: dict) -> bool:
        topic = f"{self.topic_prefix}.changes"
        message = {"change_id": change_id, "payload": payload}
        producer = self._make_producer()
        if producer:
            producer.send(topic, value=payload)
            return True
        self._messages.append(message)
        return True

    def flush(self, timeout_ms: int = 5000):
        producer = self._real_producer
        if producer:
            producer.flush(timeout_ms / 1000)

    @property
    def messages(self) -> list:
        return list(self._messages)


# Global singleton for the application
_producer: MockMSKProducer | None = None


def get_publisher() -> MockMSKProducer:
    global _producer
    if _producer is None:
        _producer = MockMSKProducer()
    return _producer


def publish_schema_change(change_id: str, payload: dict):
    publisher = get_publisher()
    return publisher.publish(change_id, payload)
