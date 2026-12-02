from app.config import settings

from .conftest import API, login, register_patient

settings.AI_PROVIDER = "demo"  # tests never call the real AI service
settings.OPENAI_API_KEY = None

RX = {
    "doctor_name": "Dr. Sen", "diagnosis": "Typhoid fever", "notes": "Rest, drink plenty of water. Review after 1 week.",
    "items": [{"medicine_name": "Paracetamol", "dosage": "500 mg", "frequency": "3 times a day", "duration_days": 5, "timing": "after food"}],
}
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def _patient(client, lang="bn", phone="9876543210"):
    register_patient(client, phone=phone, lang=lang)
    return login(client, phone)


def test_ai_status_is_demo(client):
    h = _patient(client)
    s = client.get(f"{API}/ai/status", headers=h).json()
    assert s["provider"] == "demo" and "hi" in s["offline_translation_languages"]
    assert client.get(f"{API}/ai/status").status_code == 401


def test_explain_prescription_in_patient_language(client):
    h = _patient(client, "bn")
    rx = client.post(f"{API}/prescriptions", json=RX, headers=h).json()

    r = client.post(f"{API}/ai/prescriptions/{rx['id']}/explain", headers=h)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["language"] == "bn" and d["cached"] is False
    med = d["medicines"][0]
    assert med["name"] == "Paracetamol" and med["dose"] == "500 mg"  # never changed
    assert "দিনে তিনবার" in med["how_to_take"] and "খাওয়ার পরে" in med["how_to_take"]
    assert d["disclaimer"]

    assert client.post(f"{API}/ai/prescriptions/{rx['id']}/explain", headers=h).json()["cached"] is True

    hi = client.post(f"{API}/ai/prescriptions/{rx['id']}/explain?language=hi", headers=h).json()
    assert "दिन में तीन बार" in hi["medicines"][0]["how_to_take"]
    assert any("आराम करें" in i["text"] for i in hi["instructions"])

    ta = client.post(f"{API}/ai/prescriptions/{rx['id']}/explain?language=ta", headers=h).json()
    assert "Offline demo" in ta["notice"]
    assert client.post(f"{API}/ai/prescriptions/{rx['id']}/explain?language=zz", headers=h).status_code == 422

    # changing the prescription makes the saved explanation out of date
    client.put(f"{API}/prescriptions/{rx['id']}", json={"items": [{"medicine_name": "Cetirizine", "dosage": "10 mg", "frequency": "once a day"}]}, headers=h)
    again = client.post(f"{API}/ai/prescriptions/{rx['id']}/explain", headers=h).json()
    assert again["cached"] is False and again["medicines"][0]["name"] == "Cetirizine"


def test_explain_respects_access_rules(client):
    ha = _patient(client, phone="9876543210")
    hb = _patient(client, phone="9876543211")
    rx = client.post(f"{API}/prescriptions", json=RX, headers=ha).json()
    assert client.post(f"{API}/ai/prescriptions/{rx['id']}/explain", headers=hb).status_code == 403
    assert client.post(f"{API}/ai/prescriptions/999/explain", headers=ha).status_code == 404
    assert client.post(f"{API}/ai/unknown/1/explain", headers=ha).status_code == 404


def test_explain_discharge_summary_and_report(client):
    h = _patient(client, "hi")
    ds = client.post(f"{API}/discharge-summaries", headers=h, json={
        "diagnosis": "Typhoid", "treatment_summary": "Treated with antibiotics and fluids.",
        "follow_up_instructions": "Rest. Review after 1 week.", "follow_up_date": "2026-12-01"}).json()
    d = client.post(f"{API}/ai/discharge-summaries/{ds['id']}/explain", headers=h).json()
    assert d["language"] == "hi" and "टाइफाइड" in d["summary"]
    assert "2026-12-01" in d["follow_up"]
    assert any("आराम करें" in i["text"] for i in d["instructions"])

    rp = client.post(f"{API}/medical-reports", headers=h, json={"report_type": "Blood Test", "title": "CBC", "summary": "Patient is febrile."}).json()
    r = client.post(f"{API}/ai/medical-reports/{rp['id']}/explain?language=en", headers=h).json()
    assert r["details"] == ["Patient is having fever."]


def test_extract_from_text(client):
    h = _patient(client)
    text = "Diagnosis: Malaria\nTab. Paracetamol 500 mg TDS after food for 5 days\nTab Chloroquine 250 mg OD for 3 days"
    d = client.post(f"{API}/ai/extract", json={"text": text}, headers=h).json()
    assert [m["name"] for m in d["entities"]["medicines"]] == ["Paracetamol", "Chloroquine"]
    assert d["entities"]["diseases"] == ["malaria"]
    assert "Paracetamol | 500 mg | three times a day | 5 | after food" in d["form"]["items"]
    assert client.post(f"{API}/ai/extract", json={"text": ""}, headers=h).status_code == 422


def test_extract_finds_doctor_date_and_diagnosis(client):
    h = _patient(client)
    text = "Dr. Sanjeev Saxena\nM.B.B.S., S.M.O.\nName Asha  Age 38  Date 17/7/24\nAnxiety / Gastric\nRx\nCap. Rozad 1 OD AC\nT. Ambulox 1 BD"
    f = client.post(f"{API}/ai/extract", json={"text": text}, headers=h).json()["form"]
    assert f["doctor_name"] == "Sanjeev Saxena" and f["prescribed_date"] == "2024-07-17"
    assert f["diagnosis"] == "Anxiety / Gastric"
    assert any(l.startswith("Ambulox") and "twice a day" in l for l in f["items"].split("\n"))


def test_read_photo_without_ai_gives_a_clear_answer(client):
    h = _patient(client)
    doc = client.post(f"{API}/documents", headers=h, files={"file": ("rx.png", PNG, "image/png")}).json()
    r = client.post(f"{API}/ai/documents/{doc['id']}/read", headers=h)
    assert r.status_code in (200, 503)  # 503 = no reader available; 200 = Tesseract is installed
    if r.status_code == 503:
        assert "OPENAI_API_KEY" in r.json()["detail"]


def test_knowledge_base_and_symptom_guide(client):
    h = _patient(client, "bn")
    admin = login(client, "9000000000", "AdminPass123")
    assert client.post(f"{API}/ai/knowledge/seed", headers=h).status_code == 403
    assert client.post(f"{API}/ai/knowledge/seed", headers=admin).json() == {"added": 60}
    assert client.post(f"{API}/ai/knowledge/seed", headers=admin).json() == {"added": 0}

    s = client.get(f"{API}/ai/symptoms", params={"q": "fever"}, headers=h).json()
    assert s["language"] == "bn" and s["items"][0]["title"] == "জ্বর"
    assert client.get(f"{API}/ai/symptoms", params={"q": "fever", "language": "en"}, headers=h).json()["items"][0]["title"] == "Fever"
    assert client.get(f"{API}/ai/symptoms", headers=h).json()["count"] == 10
    assert client.get(f"{API}/ai/symptoms", params={"topics": "info"}, headers=h).json()["count"] == 10
    ta = client.get(f"{API}/ai/symptoms", params={"language": "ta"}, headers=h).json()
    assert ta["items"][0]["language"] == "en" and "notice" in ta["items"][0]

    # free-text translation needs the AI key
    r = client.post(f"{API}/ai/translate", json={"text": "Drink water", "target_language": "hi"}, headers=h)
    assert r.status_code == 503


def test_guide_coverage_and_ai_translation(client, monkeypatch):
    h = _patient(client, "ta")
    admin = login(client, "9000000000", "AdminPass123")
    client.post(f"{API}/ai/knowledge/seed", headers=admin)

    cov = client.get(f"{API}/ai/knowledge/coverage", headers=admin).json()
    by = {l["code"]: l for l in cov["languages"]}
    assert cov["total"] == 20 and len(cov["languages"]) == 23
    assert by["en"]["count"] == by["hi"]["count"] == by["bn"]["count"] == 20 and by["ta"]["count"] == 0
    assert client.get(f"{API}/ai/knowledge/coverage", headers=h).status_code == 403

    # without an AI key the guides cannot be translated
    assert client.post(f"{API}/ai/knowledge/translate?language=ta", headers=admin).status_code == 503

    # with the AI (faked here) every missing guide is translated and saved once
    monkeypatch.setattr("app.nlp.llm.provider", lambda: "openai")
    monkeypatch.setattr("app.nlp.translator.translate_guide", lambda t, b, l: (f"[{l}] {t}", f"[{l}] {b}"))
    r = client.post(f"{API}/ai/knowledge/translate?language=ta&limit=12", headers=admin).json()
    assert r == {"language": "ta", "added": 12, "failed": [], "missing": 8}
    r = client.post(f"{API}/ai/knowledge/translate?language=ta", headers=admin).json()
    assert r["added"] == 8 and r["missing"] == 0
    assert client.post(f"{API}/ai/knowledge/translate?language=ta", headers=admin).json()["added"] == 0
    assert client.post(f"{API}/ai/knowledge/translate?language=en", headers=admin).status_code == 422
    assert client.post(f"{API}/ai/knowledge/translate?language=ta", headers=h).status_code == 403

    by = {l["code"]: l for l in client.get(f"{API}/ai/knowledge/coverage", headers=admin).json()["languages"]}
    assert by["ta"]["count"] == 20 and by["ta"]["machine_translated"] == 20 and by["hi"]["machine_translated"] == 0

    s = client.get(f"{API}/ai/symptoms", params={"q": "fever"}, headers=h).json()  # this patient's language is ta
    assert s["language"] == "ta" and s["items"][0]["language"] == "ta"
    assert s["items"][0]["machine_translated"] is True and s["items"][0]["title"] == "[ta] Fever"