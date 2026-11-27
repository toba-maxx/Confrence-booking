"""Reads booking messages off the SQS queue and 'sends' the confirmation email.

Nothing real is emailed - we just write the message to the logs, which end up in
CloudWatch. That's enough to show the queue working in the demo.
"""

import json
import logging
import os
import time

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("notifier")


def format_email(msg):
    return (
        f"To: {msg['email']}\n"
        f"Subject: Booking confirmed - {msg['room']}, {msg['location']} on {msg['date']}\n\n"
        f"Hi {msg['name']},\n"
        f"Your booking {msg['booking_id']} is confirmed. Total: GBP {msg['final_price']:.2f}."
    )


def handle(raw):
    msg = json.loads(raw)
    email = format_email(msg)
    log.info("CONFIRMATION EMAIL\n%s", email)
    return email


def run():
    import boto3

    queue_url = os.environ["QUEUE_URL"]
    sqs = boto3.client(
        "sqs",
        region_name=os.environ.get("AWS_REGION", "eu-west-2"),
        endpoint_url=os.environ.get("SQS_ENDPOINT") or None,
    )
    log.info("Notifier started, watching %s", queue_url)
    while True:
        # long poll so we're not hammering SQS when it's quiet
        resp = sqs.receive_message(QueueUrl=queue_url, MaxNumberOfMessages=10, WaitTimeSeconds=20)
        for message in resp.get("Messages", []):
            try:
                handle(message["Body"])
                sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=message["ReceiptHandle"])
            except Exception:
                log.exception("Could not process a message, leaving it on the queue")
        time.sleep(1)


if __name__ == "__main__":
    run()
