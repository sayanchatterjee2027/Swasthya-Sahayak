"""OCR preview keeps documents out of the database until explicitly saved."""
from .conftest import API, login, register_patient

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def test_preview_all_document_types_without_saving(client, monkeypatch):
    from app.routers import ai
    register_patient(client)
    headers = login(client, "9876543210")
    monkeypatch.setattr(ai.ocr, "read_text", lambda *_: ("Blood test: Hb 12.5\nReview with doctor", "mock"))
    monkeypatch.setattr(ai.nlp_engine, "extract", lambda text: ({"raw_text": text}, "demo"))
    for kind in ("prescription", "discharge_summary", "medical_report", "other"):
        result = client.post(f"{API}/ai/documents/preview", headers=headers,
                             files={"file": ("scan.png", PNG, "image/png")},
                             data={"document_type": kind})
        assert result.status_code == 200, result.text
        assert result.json()["text"].startswith("Blood test")
    assert client.get(f"{API}/documents", headers=headers).json() == []


def test_preview_checks_file_signature_and_access(client):
    register_patient(client)
    other = register_patient(client, phone="9876543211").json()
    headers = login(client, "9876543210")
    url = f"{API}/ai/documents/preview"
    assert client.post(url, headers=headers, files={"file": ("fake.png", b"not an image", "image/png")}).status_code == 400
    assert client.post(url, headers=headers, data={"patient_id": other["id"]},
                       files={"file": ("scan.png", PNG, "image/png")}).status_code == 403
    assert client.post(url, files={"file": ("scan.png", PNG, "image/png")}).status_code == 401
