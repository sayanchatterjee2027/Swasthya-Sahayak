"""Module 1 - medical language translation.

With an AI key: the AI translates (and rewrites in simple words) the explanation into any supported language.
Offline demo mode: ready-made templates for Hindi and Bengali only. Medicine names, doses and numbers are
always copied from the source and never changed by the translation.
"""
import json

from ..constants import SUPPORTED_LANGUAGES
from . import llm
from .simplifier import DISEASE_EN

DISCLAIMER = {
    "en": "This is a simple explanation of your doctor's instructions, not medical advice. If you are unsure, ask your doctor or health worker.",
    "hi": "यह आपके डॉक्टर के निर्देशों की सरल व्याख्या है, चिकित्सकीय सलाह नहीं। संदेह होने पर अपने डॉक्टर या स्वास्थ्य कार्यकर्ता से पूछें।",
    "bn": "এটি আপনার ডাক্তারের নির্দেশের সহজ ব্যাখ্যা, চিকিৎসা পরামর্শ নয়। সন্দেহ হলে আপনার ডাক্তার বা স্বাস্থ্যকর্মীকে জিজ্ঞাসা করুন।",
}
T = {
    "hi": {
        "freq": {"once": "दिन में एक बार", "twice": "दिन में दो बार", "three_times": "दिन में तीन बार", "four_times": "दिन में चार बार", "bedtime": "सोते समय", "sos": "ज़रूरत पड़ने पर ही"},
        "timing": {"after_food": "खाने के बाद", "before_food": "खाने से पहले", "with_food": "खाने के साथ", "night": "रात को", "morning": "सुबह"},
        "days": "{n} दिन तक", "take": "लें।",
        "diseases": {"fever": "बुखार", "typhoid": "टाइफाइड", "malaria": "मलेरिया", "dengue": "डेंगू", "diabetes": "मधुमेह (शुगर)", "hypertension": "उच्च रक्तचाप", "tuberculosis": "टीबी", "anaemia": "खून की कमी", "diarrhoea": "दस्त", "cough": "खाँसी", "cold": "सर्दी-जुकाम", "pneumonia": "निमोनिया", "asthma": "दमा", "jaundice": "पीलिया", "uti": "पेशाब का संक्रमण"},
        "summary": "आपके डॉक्टर के अनुसार आपको यह है: {d}।",
        "medicine_lines_heading": "दवाओं के मूल निर्देश", "tests_heading": "जाँच", "test_results_heading": "जाँच के नतीजे", "vitals_heading": "शरीर के माप",
        "allergies_heading": "एलर्जी", "advice_heading": "सलाह", "precautions_heading": "सावधानियाँ",
        "follow_heading": "दोबारा जाँच / अगली मुलाकात", "referrals_heading": "रेफरल",
        "other_heading": "अन्य निर्देश",
        "instr": {"rest": "आराम करें।", "fluids": "खूब पानी और तरल पदार्थ पिएँ।", "avoid_oily": "तला-भुना और मसालेदार खाना न खाएँ।", "soft_diet": "हल्का और सादा खाना खाएँ।"},
        "review_days": "{n} दिन बाद डॉक्टर को दोबारा दिखाएँ।", "review": "जाँच के लिए डॉक्टर को दोबारा दिखाएँ।",
        "follow": "अगली जाँच की तारीख: {d}",
    },
    "bn": {
        "freq": {"once": "দিনে একবার", "twice": "দিনে দুইবার", "three_times": "দিনে তিনবার", "four_times": "দিনে চারবার", "bedtime": "ঘুমানোর আগে", "sos": "প্রয়োজন হলেই"},
        "timing": {"after_food": "খাওয়ার পরে", "before_food": "খাওয়ার আগে", "with_food": "খাবারের সাথে", "night": "রাতে", "morning": "সকালে"},
        "days": "{n} দিন ধরে", "take": "খান।",
        "diseases": {"fever": "জ্বর", "typhoid": "টাইফয়েড", "malaria": "ম্যালেরিয়া", "dengue": "ডেঙ্গু", "diabetes": "ডায়াবেটিস (সুগার)", "hypertension": "উচ্চ রক্তচাপ", "tuberculosis": "টিবি", "anaemia": "রক্তাল্পতা", "diarrhoea": "ডায়রিয়া", "cough": "কাশি", "cold": "সর্দি-কাশি", "pneumonia": "নিউমোনিয়া", "asthma": "হাঁপানি", "jaundice": "জন্ডিস", "uti": "মূত্রনালির সংক্রমণ"},
        "summary": "আপনার ডাক্তারের মতে আপনার হয়েছে: {d}।",
        "medicine_lines_heading": "ওষুধের মূল নির্দেশ", "tests_heading": "পরীক্ষা", "test_results_heading": "পরীক্ষার ফলাফল", "vitals_heading": "শারীরিক মাপ",
        "allergies_heading": "অ্যালার্জি", "advice_heading": "পরামর্শ", "precautions_heading": "সতর্কতা",
        "follow_heading": "ফলো-আপ / পরবর্তী সাক্ষাৎ", "referrals_heading": "রেফারেল",
        "other_heading": "অন্যান্য নির্দেশ",
        "instr": {"rest": "বিশ্রাম নিন।", "fluids": "প্রচুর জল ও তরল পান করুন।", "avoid_oily": "ভাজাভুজি ও ঝাল-মশলাদার খাবার এড়িয়ে চলুন।", "soft_diet": "হালকা ও নরম খাবার খান।"},
        "review_days": "{n} দিন পরে আবার ডাক্তার দেখান।", "review": "পরীক্ষার জন্য আবার ডাক্তার দেখান।",
        "follow": "পরবর্তী পরীক্ষার তারিখ: {d}",
    },
}
DEMO_LANGS = ("en", "hi", "bn")


def _demo(simple: dict, lang: str) -> dict:
    out = dict(simple)
    out["language"] = lang
    out["disclaimer"] = DISCLAIMER.get(lang, DISCLAIMER["en"])
    if lang == "en":
        return out
    t = T[lang]
    meds = []
    for m in simple["medicines"]:
        head = m["name"] + (" " + m["dose"] if m.get("dose") else "")
        parts = []
        if m.get("frequency_key"):
            parts.append(t["freq"][m["frequency_key"]])
        if m.get("timing_key"):
            parts.append(t["timing"][m["timing_key"]])
        if m.get("duration_days"):
            parts.append(t["days"].format(n=m["duration_days"]))
        how = (", ".join(parts) + " " + t["take"]) if parts else t["take"]
        meds.append({**m, "how_to_take": f"{head}: {how}"})
    out["medicines"] = meds
    names = [t["diseases"].get(k, DISEASE_EN.get(k, k)) for k in simple.get("disease_keys") or []]
    out["diagnosis"] = names or simple["diagnosis"]
    out["summary"] = t["summary"].format(d=", ".join(names)) if names else ""
    out["instructions"] = [
        {**i, "text": (t["review_days"].format(n=i["days"]) if i.get("days") else t["review"]) if i["key"] == "review" else t["instr"].get(i["key"], i["text"])}
        for i in simple["instructions"]
    ]
    for key in ("medicine_lines", "tests", "test_results", "vitals", "allergies", "advice", "precautions",
                "follow_up_details", "referrals", "other_details"):
        out[key] = list(simple.get(key) or [])
    out["section_labels"] = {
        "tests": "Tests and investigations", "test_results": "Test results",
        "vitals": "Vital signs", "allergies": "Allergies",
        "advice": "Doctor's advice", "precautions": "Precautions and warnings",
        "follow_up_details": "Follow-up instructions", "referrals": "Referrals",
        "other_details": "Other prescription details",
    }
    out["section_labels"] = {key: t[label] for key, label in (
        ("medicine_lines", "medicine_lines_heading"), ("tests", "tests_heading"), ("test_results", "test_results_heading"),
        ("vitals", "vitals_heading"), ("allergies", "allergies_heading"),
        ("advice", "advice_heading"), ("precautions", "precautions_heading"),
        ("follow_up_details", "follow_heading"), ("referrals", "referrals_heading"),
        ("other_details", "other_heading"))}
    out["follow_up"] = t["follow"].format(d=simple["follow_up_date"]) if simple.get("follow_up_date") else None
    if simple.get("details"):
        out["notice"] = "Offline demo mode: the free-text parts of this document are shown in English. Add an AI key to translate them."
    return out


def explain(simple: dict, lang: str) -> tuple:
    """Returns (translated_explanation, provider_used)."""
    if lang not in SUPPORTED_LANGUAGES:
        raise ValueError("Unsupported language")
    if llm.provider() == "openai":
        name = SUPPORTED_LANGUAGES[lang]
        src = {
            "overview": "",
            "summary": simple["summary"], "diagnosis": simple["diagnosis"],
            "medicines": [{"name": m["name"], "dose": m["dose"], "how_to_take": m["how_to_take"]} for m in simple["medicines"]],
            "instructions": [i["text"] for i in simple["instructions"]],
            "follow_up": simple.get("follow_up"), "details": simple.get("details") or [],
            "patient_name": simple.get("patient_name"), "patient_age": simple.get("patient_age"),
            "patient_gender": simple.get("patient_gender"), "doctor_name": simple.get("doctor_name"),
            "doctor_qualification": simple.get("doctor_qualification"), "hospital_name": simple.get("hospital_name"),
            "prescribed_date": simple.get("prescribed_date"),
            "medicine_lines": simple.get("medicine_lines") or [],
            "tests": simple.get("tests") or [], "test_results": simple.get("test_results") or [],
            "vitals": simple.get("vitals") or [], "allergies": simple.get("allergies") or [],
            "advice": simple.get("advice") or [], "precautions": simple.get("precautions") or [],
            "follow_up_details": simple.get("follow_up_details") or [],
            "referrals": simple.get("referrals") or [], "other_details": simple.get("other_details") or [],
            "section_labels": {"explanation_heading":"Complete prescription in simple words","patient_label":"Patient","doctor_label":"Doctor / hospital","date_label":"Date","diagnosis_label":"What the doctor has written","medicines_heading":"Medicines and how to take them","instructions_heading":"Care instructions","follow_up_heading":"Follow-up","medicine_lines":"Original medicine directions","tests":"Tests and investigations","test_results":"Test results",
                               "vitals":"Vital signs","allergies":"Allergies","advice":"Doctor's advice",
                               "precautions":"Precautions and warnings","follow_up_details":"Follow-up instructions",
                               "referrals":"Referrals","other_details":"Other prescription details"},
            "disclaimer": DISCLAIMER["en"],
        }
        system = (
            f"You are a careful patient-facing medical prescription explainer. Write the explanation in {name} using "
            "short, complete, natural sentences and simple everyday words that a person with little medical knowledge can understand. "
            "Start with an overview: write a short, natural patient-friendly paragraph explaining who the prescription is for, what symptoms or condition are written, and what the overall plan says. Only mention facts present in the prescription; do not infer a diagnosis or medicine purpose. Put this paragraph in the overview field. Then explain the prescription section by section. For each medicine, make how_to_take a clear sentence "
            "that preserves the medicine name, strength, dose, frequency, timing and duration exactly as provided. "
            "Turn tests, results, vital signs, allergies, advice, precautions, follow-up instructions, referrals and other details "
            "into clear simple sentences without losing any source information. Keep names, doses, numbers, dates and medical values "
            "exactly as written. Do not guess unreadable text, diagnose beyond the source, invent a reason for a medicine, or add, "
            "remove or change medical advice. If a detail is unclear, say it is unclear and should be confirmed with the doctor or pharmacist. "
            "Translate every value in section_labels into the requested language too, while keeping the keys unchanged. Return JSON with exactly the same keys and list lengths as the input."
        )
        try:
            r = llm.chat_json(system, json.dumps(src, ensure_ascii=False))
            meds, instr = r.get("medicines") or [], r.get("instructions") or []
            translated_sections = {}
            for key in ("medicine_lines", "tests", "test_results", "vitals", "allergies", "advice", "precautions",
                        "follow_up_details", "referrals", "other_details"):
                values = r.get(key) or []
                if len(values) != len(simple.get(key) or []):
                    raise llm.AIUnavailable("The AI translation did not match the prescription sections, so it was not used.")
                translated_sections[key] = [str(x) for x in values]
            if len(meds) != len(simple["medicines"]) or len(instr) != len(simple["instructions"]):
                raise llm.AIUnavailable("The AI translation did not match the original, so it was not used.")
            out = dict(simple)
            out.update({
                "language": lang,
                "overview": str(r.get("overview") or ""),
                "summary": str(r.get("summary") or ""),
                "diagnosis": [str(x) for x in (r.get("diagnosis") or [])],
                # names and doses are always copied from the source, never from the translation
                "medicines": [{**s, "how_to_take": str(t.get("how_to_take") or s["how_to_take"])} for s, t in zip(simple["medicines"], meds)],
                "instructions": [{**s, "text": str(t)} for s, t in zip(simple["instructions"], instr)],
                "follow_up": r.get("follow_up") if isinstance(r.get("follow_up"), str) else simple.get("follow_up"),
                **translated_sections,
                "section_labels": r.get("section_labels") if isinstance(r.get("section_labels"), dict) else src["section_labels"],
                "details": [str(x) for x in (r.get("details") or [])],
                "patient_name": simple.get("patient_name"), "patient_age": simple.get("patient_age"),
                "patient_gender": simple.get("patient_gender"), "doctor_name": simple.get("doctor_name"),
                "doctor_qualification": simple.get("doctor_qualification"), "hospital_name": simple.get("hospital_name"),
                "prescribed_date": simple.get("prescribed_date"),
                "disclaimer": str(r.get("disclaimer") or DISCLAIMER["en"]),
            })
            return out, "openai"
        except llm.AIUnavailable as e:
            out = _demo(simple, lang if lang in DEMO_LANGS else "en")
            out["notice"] = "AI translation was not available (" + str(e) + "). Showing the offline version."
            return out, "demo"
    out = _demo(simple, lang if lang in DEMO_LANGS else "en")
    if lang not in DEMO_LANGS:
        out["language"] = lang
        out["notice"] = "Offline demo mode can translate only into Hindi and Bengali. Add an AI key to use this language. Showing English."
    return out, "demo"


def translate_text(text: str, lang: str) -> str:
    """Free-text translation. Needs the AI; the offline demo cannot do this."""
    if lang not in SUPPORTED_LANGUAGES:
        raise ValueError("Unsupported language")
    if lang == "en":
        return text
    if llm.provider() != "openai":
        raise llm.AIUnavailable("Free-text translation needs an AI key. Add OPENAI_API_KEY to the .env file.")
    system = (
        f"Translate the text into {SUPPORTED_LANGUAGES[lang]} using simple everyday words. Keep medicine names, doses, "
        "numbers and dates exactly as written. Do not add or remove information. Return only the translation."
    )
    return llm.chat_text(system, text)


def translate_guide(title: str, body: str, lang: str) -> tuple:
    """Translate one health guide (title and text) with the AI. Returns (title, body)."""
    if lang not in SUPPORTED_LANGUAGES:
        raise ValueError("Unsupported language")
    if llm.provider() != "openai":
        raise llm.AIUnavailable("Translating guides needs an AI key. Add OPENAI_API_KEY to the .env file.")
    system = (
        f"You translate health guides for rural patients into {SUPPORTED_LANGUAGES[lang]}, written in the script normally "
        "used for that language. Use short, simple, everyday words. Keep numbers, phone numbers such as 112 and 108, and "
        "the abbreviation ORS exactly as written. Do not add, remove or change any medical advice, warning or "
        "when-to-see-a-doctor advice. Return JSON with exactly two keys: title and body."
    )
    r = llm.chat_json(system, json.dumps({"title": title, "body": body}, ensure_ascii=False))
    t, b = r.get("title"), r.get("body")
    if not (isinstance(t, str) and isinstance(b, str) and t.strip() and b.strip()):
        raise llm.AIUnavailable("The AI translation was incomplete, so it was not saved.")
    return t.strip(), b.strip()