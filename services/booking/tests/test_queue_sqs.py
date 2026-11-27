"""Checks the real SQS code path using moto (a fake, in-memory AWS)."""

import json

import boto3
import pytest
from moto import mock_aws


@pytest.fixture
def sqs_url(monkeypatch):
    with mock_aws():
        client = boto3.client("sqs", region_name="eu-west-2")
        url = client.create_queue(QueueName="booking-confirmations")["QueueUrl"]
        monkeypatch.setenv("QUEUE_URL", url)
        monkeypatch.setenv("AWS_REGION", "eu-west-2")
        yield url


def test_send_puts_a_message_on_the_queue(sqs_url):
    from app import Queue

    msg = {
        "booking_id": "b1",
        "email": "a@b.com",
        "name": "A",
        "room": "Pod 3",
        "location": "London",
        "date": "2026-12-10",
        "final_price": 55.0,
    }
    assert Queue().send(msg) is True

    got = boto3.client("sqs", region_name="eu-west-2").receive_message(QueueUrl=sqs_url)
    body = json.loads(got["Messages"][0]["Body"])
    assert body["booking_id"] == "b1"


def test_send_is_a_no_op_without_a_queue(monkeypatch):
    monkeypatch.delenv("QUEUE_URL", raising=False)
    from app import Queue

    assert Queue().send({"booking_id": "x"}) is False
