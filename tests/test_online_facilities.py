import json
from unittest.mock import Mock, patch

import pytest

from app.config import settings
from app.online_facilities import CACHE, OnlineFacilitySearch, parse_response, search_online
from tests.conftest import API, login, register_patient


def sample_response():
    return {"status": "completed", "output": [
        {"type": "web_search_call", "status": "completed", "action": {"sources": [
            {"url": "https://example.test/lab", "title": "Lab directory"}
        ]}},
        {"type": "message", "content": [{"type": "output_text", "text": json.dumps({"places": [
            {"name": "Example Lab", "facility_type": "laboratory", "address": "Example city", "phone": "", "details": "", "source_url": "https://example.test/lab"},
            {"name": "Unfounded Lab", "address": "Example city", "phone": "", "details": "", "source_url": "https://invented.test/"}
        ]}), "annotations": []}]}
    ]}


def test_only_source_backed_listings_and_google_maps_urls():
    rows = parse_response(sample_response())
    assert len(rows) == 1
    assert rows[0]["name"] == "Example Lab"
    assert rows[0]["maps_url"].startswith("https://www.google.com/maps/search/?api=1&query=")
    assert "Example+Lab" in rows[0]["maps_url"]
    data = sample_response()
    data["output"].pop(0)
    with pytest.raises(RuntimeError):
        parse_response(data)


def test_explicit_online_search_endpoint(client, monkeypatch):
    register_patient(client)
    headers = login(client, "9876543210")
    endpoint = f"{API}/facilities/online-search"
    body = {"term": "Diagnostic labs", "area": "Example city", "radius": 10}
    monkeypatch.setattr(settings, "OPENAI_API_KEY", None)
    assert client.post(endpoint, json=body, headers=headers).status_code == 503
    assert client.post(endpoint, json=body).status_code == 401
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "test-only-key")
    CACHE.clear()
    with patch("app.online_facilities.httpx.Client") as factory:
        upstream = factory.return_value.__enter__.return_value
        response = Mock()
        response.json.return_value = sample_response()
        upstream.post.return_value = response
        result = client.post(endpoint, json=body, headers=headers)
        assert result.status_code == 200, result.text
        assert len(result.json()["places"]) == 1
        request = upstream.post.call_args.kwargs["json"]
        assert request["tools"] == [{"type": "web_search"}]
        assert request["tool_choice"] == "required"
        assert request["store"] is False
        assert "Example city" in request["input"]
        assert "9876543210" not in request["input"]
        assert client.post(endpoint, json=body, headers=headers).status_code == 200
        assert upstream.post.call_count == 1
    CACHE.clear()


def test_blood_test_search_excludes_hospitals_and_nonmatching_centres():
    data = sample_response()
    content = data["output"][1]["content"][0]
    payload = json.loads(content["text"])
    examples = [
        ("District Hospital", "hospital", "Blood tests available"),
        ("Example Nursing Home", "laboratory", "Pathology lab"),
        ("Scan Point", "imaging_centre", "MRI"),
        ("Generic Diagnostics", "diagnostic_centre", "Ultrasound"),
        ("Blood Sample Point", "sample_collection", ""),
        ("Pathology Diagnostics", "diagnostic_centre", "Clinical pathology"),
    ]
    for name, facility_type, details in examples:
        payload["places"].append({"name": name, "facility_type": facility_type,
                                  "address": "Example city", "details": details,
                                  "source_url": "https://example.test/lab"})
    content["text"] = json.dumps(payload)
    for term in ("Blood test laboratory", "Pathology laboratory", "CBC"):
        assert [p["name"] for p in parse_response(data, term)] == [
            "Example Lab", "Blood Sample Point", "Pathology Diagnostics"]
