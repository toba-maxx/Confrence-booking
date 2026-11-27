import json

from worker import handle


def test_process_formats_confirmation_email():
    msg = {
        "booking_id": "b1",
        "email": "user@example.com",
        "name": "Test User",
        "room": "Pod 3",
        "location": "London",
        "date": "2026-12-10",
        "final_price": 55.0,
    }
    email = handle(json.dumps(msg))
    assert "To: user@example.com" in email
    assert "Pod 3, London on 2026-12-10" in email
    assert "GBP 55.00" in email
