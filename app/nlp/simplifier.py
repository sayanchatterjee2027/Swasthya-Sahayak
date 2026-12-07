"""Module 2 - medical terminology simplification (plain-language English step)."""
import re

FREQ_EN = {"once": "once a day", "twice": "twice a day", "three_times": "three times a day",
           "four_times": "four times a day", "bedtime": "at bedtime", "sos": "only when needed"}
TIMING_EN = {"after_food": "after food", "before_food": "before food", "with_food": "with food",
             "night": "at night", "morning": "in the morning"}
DISEASE_EN = {"fever": "fever", "typhoid": "typhoid fever", "malaria": "malaria", "dengue": "dengue",
              "diabetes": "diabetes (high blood sugar)", "hypertension": "high blood pressure",
              "tuberculosis": "TB (tuberculosis)", "anaemia": "anaemia (low blood)",
              "diarrhoea": "loose motions (diarrhoea)", "cough": "cough", "cold": "common cold",
              "pneumonia": "pneumonia (lung infection)", "asthma": "asthma (breathing trouble)",
              "jaundice": "jaundice", "uti": "urine infection"}
INSTRUCTION_EN = {"rest": "Take rest.", "fluids": "Drink plenty of water and other fluids.",
                  "avoid_oily": "Do not eat oily, fried or spicy food.", "soft_diet": "Eat light and soft food."}
GLOSSARY = {"hypertension": "high blood pressure", "pyrexia": "fever", "analgesic": "pain-relief medicine",
            "antipyretic": "fever-reducing medicine", "antibiotic": "medicine that kills germs",
            "antihistamine": "allergy medicine", "antacid": "medicine for acidity", "anti-emetic": "medicine to stop vomiting",
            "edema": "swelling", "oedema": "swelling", "dyspnea": "breathlessness", "dyspnoea": "breathlessness",
            "tachycardia": "fast heartbeat", "febrile": "having fever", "afebrile": "without fever",
            "prophylaxis": "prevention", "contraindicated": "not safe to use", "adverse effect": "side effect",
            "oral": "by mouth", "discharged": "sent home", "etiology": "cause", "prognosis": "expected recovery"}


def simplify_text(text: str) -> str:
    out = text or ""
    for term, plain in GLOSSARY.items():
        out = re.sub(rf"(?<!\w){re.escape(term)}(?!\w)", plain, out, flags=re.I)
    return out


def review_text(days) -> str:
    return f"See the doctor again after {days} days." if days else "See the doctor again for a check-up."


def how_to_take(m: dict) -> str:
    head = "Take " + m["name"] + (f" {m['dose']}" if m.get("dose") else "")
    parts = []
    if m.get("frequency_key"):
        parts.append(FREQ_EN.get(m["frequency_key"], ""))
    elif m.get("frequency_text"):
        parts.append(m["frequency_text"])
    if m.get("timing_key"):
        parts.append(TIMING_EN.get(m["timing_key"], ""))
    if m.get("duration_days"):
        parts.append(f"for {m['duration_days']} days")
    return head + (", " + ", ".join(p for p in parts if p) if parts else "") + "."


def simplify(entities: dict, title: str = "Prescription") -> dict:
    meds = [{"name": m["name"], "dose": m.get("dose"), "how_to_take": how_to_take(m),
             "frequency_key": m.get("frequency_key"), "timing_key": m.get("timing_key"),
             "duration_days": m.get("duration_days")} for m in entities.get("medicines") or []]
    keys = entities.get("diseases") or []
    instructions = []
    for item in entities.get("instructions") or []:
        text = review_text(item.get("days")) if item["key"] == "review" else INSTRUCTION_EN.get(item["key"], "")
        if text:
            instructions.append({"key": item["key"], "days": item.get("days"), "text": text})
    diagnosis = [DISEASE_EN[k] for k in keys if k in DISEASE_EN]
    if not diagnosis and entities.get("diagnosis"):
        diagnosis = [simplify_text(entities["diagnosis"])]
    summary = ("Your doctor says you have: " + ", ".join(diagnosis) + ".") if diagnosis else ""
    def clean_lines(key):
        value = entities.get(key) or []
        if isinstance(value, str):
            value = [value]
        return [simplify_text(str(x).strip()) for x in value if str(x).strip()]
    return {"title": title, "summary": summary, "diagnosis": diagnosis, "disease_keys": keys,
            "patient_name": entities.get("patient_name"), "patient_age": entities.get("patient_age"),
            "patient_gender": entities.get("patient_gender"), "doctor_name": entities.get("doctor_name"),
            "doctor_qualification": entities.get("doctor_qualification"), "hospital_name": entities.get("hospital_name"),
            "prescribed_date": str(entities.get("prescribed_date")) if entities.get("prescribed_date") else None,
            "medicines": meds, "instructions": instructions,
            "medicine_lines": clean_lines("medicine_lines"),
            "tests": clean_lines("tests"), "test_results": clean_lines("test_results"),
            "vitals": clean_lines("vitals"), "allergies": clean_lines("allergies"),
            "advice": clean_lines("advice"), "precautions": clean_lines("precautions"),
            "follow_up_details": clean_lines("follow_up_details"), "referrals": clean_lines("referrals"),
            "other_details": clean_lines("other_details"), "follow_up": None,
            "details": [simplify_text(d) for d in (entities.get("details") or []) if d]}
