from datetime import timedelta

from app.db.base import utcnow


def test_administrator_catalog_workflow(client, admin_headers):
    event_input = {"kind": "EVENT", "title": "Backend Meetup", "genre": "Technology",
                   "language": "English", "duration_minutes": 90}
    event = client.post("/api/v1/admin/events", headers=admin_headers, json=event_input)
    assert event.status_code == 201, event.text
    event_id = event.json()["id"]
    updated = client.put(f"/api/v1/admin/events/{event_id}", headers=admin_headers,
                          json={**event_input, "title": "Chennai Backend Meetup"})
    assert updated.json()["title"] == "Chennai Backend Meetup"
    venue_input = {"name": "Meetup Hall", "city": "Chennai", "address": "Demo location"}
    venue = client.post("/api/v1/admin/venues", headers=admin_headers, json=venue_input)
    assert venue.status_code == 201, venue.text
    venue_id = venue.json()["id"]
    assert client.put(f"/api/v1/admin/venues/{venue_id}", headers=admin_headers,
                       json=venue_input).status_code == 200
    screen_input = {"venue_id": venue_id, "name": "Main Hall"}
    screen = client.post("/api/v1/admin/screens", headers=admin_headers, json=screen_input)
    assert screen.status_code == 201, screen.text
    screen_id = screen.json()["id"]
    assert client.put(f"/api/v1/admin/screens/{screen_id}", headers=admin_headers,
                       json=screen_input).status_code == 200
    assert client.put(f"/api/v1/admin/screens/{screen_id}/layout", headers=admin_headers,
        json={"seats": [{"row_label": "A", "seat_number": 1}]}).status_code == 200
    now = utcnow()
    show = client.post("/api/v1/admin/shows", headers=admin_headers, json={
        "event_id": event_id, "screen_id": screen_id,
        "starts_at": (now + timedelta(days=1)).isoformat(),
        "ends_at": (now + timedelta(days=1, hours=2)).isoformat(),
        "booking_closes_at": (now + timedelta(hours=23)).isoformat(), "price_paise": 10000})
    assert show.status_code == 201, show.text
    cancelled = client.post(f"/api/v1/admin/shows/{show.json()['id']}/cancel", headers=admin_headers)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
