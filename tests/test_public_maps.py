from unittest.mock import Mock, patch

import httpx
import pytest

from app.public_maps import CACHE, MapLookup, lookup, overpass_query
from tests.conftest import API, login, register_patient


def test_public_map_query_is_bounded_and_includes_facility_names():
    query = overpass_query(23, 88, 5)
    assert '["name"~' in query
    assert '["amenity"' in query
    assert "(22.95" in query
    assert "out center;" in query


def test_public_map_proxy_uses_backup_and_caches_response(client):
    register_patient(client)
    headers = login(client, "9876543210")
    body = {"provider": "overpass", "latitude": 23, "longitude": 88, "radius": 5}
    endpoint = f"{API}/facilities/public-map"
    CACHE.clear()
    with patch("app.public_maps.httpx.Client") as factory:
        upstream = factory.return_value.__enter__.return_value
        response = Mock()
        response.json.return_value = {"elements": [{"type": "node", "id": 1, "lat": 23, "lon": 88, "tags": {"name": "Example Lab"}}]}
        upstream.post.side_effect = [httpx.ConnectError("unavailable"), response]
        assert client.post(endpoint, json=body).status_code == 401
        result = client.post(endpoint, json=body, headers=headers)
        assert result.status_code == 200, result.text
        assert result.json()["elements"][0]["tags"]["name"] == "Example Lab"
        assert upstream.post.call_count == 2
        assert client.post(endpoint, json=body, headers=headers).status_code == 200
        assert upstream.post.call_count == 2
        assert client.post(endpoint, json={**body, "radius": 500}, headers=headers).status_code == 422
    CACHE.clear()
