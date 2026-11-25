"""Module 3 - NLP processing engine.

Finds diseases, medicines (dose, how often, when, how long) and treatment instructions in medical text.
Offline: simple rules that understand English prescriptions. With an AI key: the AI does the extraction,
and the rules are the fallback if the AI is unavailable.
"""
import re
from datetime import date
from typing import Optional

from . import llm


def _w(p: str) -> str:
    return rf"(?<!\w)(?:{p})(?!\w)"


FREQ_PATTERNS = [
    ("four_times", _w(r"q\.?i\.?d|four times|4 times|4x")),
    ("three_times", _w(r"t\.?d\.?s|t\.?i\.?d|three times|thrice|3 times|3x")),
    ("twice", _w(r"b\.?d|b\.?i\.?d|twice|two times|2 times|2x")),
    ("once", _w(r"o\.?d|once|one time|1 time|1x|daily|every day")),
    ("sos", _w(r"sos|s\.o\.s|prn|if needed|when needed|as needed")),
    ("bedtime", _w(r"h\.?s|bedtime|at night|nocte")),
]
TIMING_PATTERNS = [
    ("after_food", _w(r"after (?:food|meals?|eating|breakfast|lunch|dinner)|p\.?c")),
    ("before_food", _w(r"before (?:food|meals?|eating|breakfast|lunch|dinner)|empty stomach|a\.?c")),
    ("with_food", _w(r"with (?:food|meals?)")),
    ("night", _w(r"at night|bedtime|nocte")),
    ("morning", _w(r"in the morning|morning")),
]
NUM_PATTERN = re.compile(r"(?<!\d)([0-2])\s*-\s*([0-2])\s*-\s*([0-2])(?!\d)")
DOSE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)\s*(mg|mcg|µg|ml|g|iu|units?)(?!\w)", re.I)
DURATION = re.compile(r"(?<!\d)(\d+)\s*(days?|weeks?|wks?|months?)(?!\w)", re.I)
MED_PREFIX = re.compile(
    r"^\s*(?:\d+\s*[.)]\s*)?(?:rx\s*[:.]?\s*)?(?:tab(?:let)?|cap(?:sule)?|syp|syrup|inj(?:ection)?|oint(?:ment)?|drops?|susp(?:ension)?|t(?=\.))(?!\w)\.?\s*",
    re.I,
)

DISEASES = {
    "fever": _w(r"fever|pyrexia"),
    "typhoid": _w(r"typhoid(?: fever)?|enteric fever"),
    "malaria": _w(r"malaria"),
    "dengue": _w(r"dengue(?: fever)?"),
    "diabetes": _w(r"diabetes|diabetes mellitus|dm|high blood sugar"),
    "hypertension": _w(r"hypertension|high blood pressure|htn"),
    "tuberculosis": _w(r"tuberculosis|tb"),
    "anaemia": _w(r"anaemia|anemia"),
    "diarrhoea": _w(r"diarrh?oea|diarrhea|loose motions?"),
    "cough": _w(r"cough"),
    "cold": _w(r"common cold|urti"),
    "pneumonia": _w(r"pneumonia"),
    "asthma": _w(r"asthma"),
    "jaundice": _w(r"jaundice"),
    "uti": _w(r"uti|urinary tract infection|urine infection"),
}


_D = r"(\d{1,2})\s*[/\-.]\s*(\d{1,2})\s*[/\-.]\s*(\d{4}|\d{2})(?!\d)"


def parse_date(text: str) -> Optional[str]:
    """First valid past date (day first, as written in India) as YYYY-MM-DD. A date after the word 'Date' wins."""
    t = text or ""
    labelled = re.search(r"date[^\d]{0,8}(?<!\d)" + _D, t, re.I)
    candidates = ([labelled] if labelled else []) + list(re.finditer(r"(?<!\d)" + _D, t))
    for m in candidates:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            dt = date(y + 2000 if y < 100 else y, mo, d)
        except ValueError:
            continue
        if dt <= date.today():
            return dt.isoformat()
    return None


def clean_doctor(name) -> Optional[str]:
    n = re.sub(r"^\s*dr\.?\s*", "", str(name or ""), flags=re.I).strip(" ,.-")
    return n or None


def parse_frequency(text: str) -> Optional[str]:
    t = text or ""
    m = NUM_PATTERN.search(t)
    if m:
        return {1: "once", 2: "twice", 3: "three_times", 4: "four_times"}.get(sum(int(x) for x in m.groups()))
    for key, pat in FREQ_PATTERNS:
        if re.search(pat, t, re.I):
            return key
    return None


def parse_timing(text: str) -> Optional[str]:
    for key, pat in TIMING_PATTERNS:
        if re.search(pat, text or "", re.I):
            return key
    return None


def parse_duration(text: str) -> Optional[int]:
    m = DURATION.search(text or "")
    if not m:
        return None
    n, unit = int(m.group(1)), m.group(2).lower()
    return n * 7 if unit.startswith("w") else n * 30 if unit.startswith("m") else n


def parse_medicine_line(line: str) -> Optional[dict]:
    l = (line or "").strip(" -•*\t")
    if not l:
        return None
    pm = MED_PREFIX.match(l)
    dose = DOSE.search(l)
    freq = parse_frequency(l)
    if not pm and not (dose and freq):
        return None
    rest = l[pm.end():] if pm else re.sub(r"^\s*\d+\s*[.)]\s*", "", l)
    cut = len(rest)
    for pat in [DOSE.pattern] + [p for _, p in FREQ_PATTERNS] + [p for _, p in TIMING_PATTERNS] + [r"(?<!\w)for\s+\d", r"(?<=\s)\d"]:
        m = re.search(pat, rest, re.I)
        if m and m.start() > 0:
            cut = min(cut, m.start())
    name = rest[:cut].strip(" ,:;-+")
    if not name:
        return None
    return {
        "name": name,
        "dose": f"{dose.group(1)} {dose.group(2)}" if dose else None,
        "frequency_key": freq,
        "frequency_text": None,
        "timing_key": parse_timing(l),
        "duration_days": parse_duration(l),
    }


def find_diseases(text: str) -> list:
    spans = []
    for key, pat in DISEASES.items():
        m = re.search(pat, text or "", re.I)
        if m:
            spans.append((m.start(), m.end(), key))
    # "typhoid fever" should count once, not also as "fever"
    keep = [x for x in spans if not any(o is not x and o[0] <= x[0] and x[1] <= o[1] and (o[1] - o[0]) > (x[1] - x[0]) for o in spans)]
    return [k for _, _, k in sorted(keep)]


def extract_instructions(text: str) -> list:
    t = text or ""
    out = []
    if re.search(_w(r"bed rest|rest"), t, re.I):
        out.append({"key": "rest", "days": None})
    if re.search(r"plenty of (?:water|fluids)|(?:drink|take) (?:more |lots of )?(?:water|fluids)|(?<!\w)ors(?!\w)|hydrat", t, re.I):
        out.append({"key": "fluids", "days": None})
    m = re.search(r"(?:review|follow[\s-]?up|revisit|come back|see (?:the )?doctor|visit)[^.;\n]*?(?:after|in)\s+(\d+|a|one)\s*(days?|weeks?)", t, re.I)
    if m:
        n = 1 if m.group(1).lower() in ("a", "one") else int(m.group(1))
        out.append({"key": "review", "days": n * 7 if m.group(2).lower().startswith("w") else n})
    elif re.search(r"review|follow[\s-]?up|revisit|come back", t, re.I):
        out.append({"key": "review", "days": None})
    if re.search(r"avoid[^.;\n]*(?:oily|spicy|fried)", t, re.I):
        out.append({"key": "avoid_oily", "days": None})
    if re.search(r"(?:soft|light|bland)\s+diet", t, re.I):
        out.append({"key": "soft_diet", "days": None})
    return out


def rule_entities(text: str) -> dict:
    t = text or ""
    meds = [m for m in (parse_medicine_line(l) for l in re.split(r"[\n;]+", t)) if m]
    dx = re.search(r"(?:diagnosis|dx|impression|diagnosed with)\s*[:\-]?\s*([^\n;]+)", t, re.I)
    diagnosis = dx.group(1).strip() if dx else None
    if not diagnosis:  # handwritten style: the complaint is written on the line just above "Rx"
        lines = [l.strip() for l in t.split("\n")]
        for i, l in enumerate(lines):
            if i and re.fullmatch(r"(?:rx|r/?x)\s*[:.]?", l, re.I):
                prev = lines[i - 1]
                if 2 < len(prev) < 60 and not re.search(r"\d", prev) and not parse_medicine_line(prev):
                    diagnosis = prev
                    break
    doc = re.search(r"\bDr\.?[ \t]+([A-Z][A-Za-z.]*(?:[ \t]+[A-Z][A-Za-z]*){0,2})", t)
    return {
        "diagnosis": diagnosis,
        "diseases": find_diseases(diagnosis or t),
        "medicines": meds,
        "instructions": extract_instructions(t),
        "doctor_name": clean_doctor(doc.group(1)) if doc else None,
        "prescribed_date": parse_date(t),
    }


EXTRACT_SYSTEM = (
    "You extract structured data from medical documents such as prescriptions and discharge summaries. "
    "Return JSON only, with these keys: diagnosis (the condition or complaint the doctor wrote, often near the top "
    "or just above 'Rx', for example 'Anxiety / Gastric'; string or null), diseases (list of strings), "
    "doctor_name (the doctor's name from the letterhead or signature, without the title Dr; string or null), "
    "date (the date written on the prescription, exactly as written; string or null), "
    "medicines (list of objects with name, dose, frequency, timing, duration_days as an integer or null, instructions), "
    "instructions (list of short strings). "
    "Copy medicine names and doses exactly as written. Never invent a medicine, dose or number that is "
    "not in the text. Use null when something is not stated."
)


def _from_ai(raw: dict) -> dict:
    meds = []
    for m in raw.get("medicines") or []:
        if not isinstance(m, dict) or not m.get("name"):
            continue
        freq = str(m.get("frequency") or "")
        meds.append({
            "name": str(m["name"]).strip(),
            "dose": (str(m["dose"]).strip() if m.get("dose") else None),
            "frequency_key": parse_frequency(freq),
            "frequency_text": freq or None,
            "timing_key": parse_timing(str(m.get("timing") or "") + " " + str(m.get("instructions") or "")),
            "duration_days": m.get("duration_days") if isinstance(m.get("duration_days"), int) else parse_duration(freq),
        })
    notes = " ".join(str(x) for x in (raw.get("instructions") or []))
    dx = raw.get("diagnosis")
    return {
        "diagnosis": dx if isinstance(dx, str) else None,
        "diseases": find_diseases(f"{dx or ''} {' '.join(str(d) for d in (raw.get('diseases') or []))}"),
        "medicines": meds,
        "instructions": extract_instructions(notes),
        "doctor_name": clean_doctor(raw.get("doctor_name")) if isinstance(raw.get("doctor_name"), str) else None,
        "prescribed_date": parse_date(str(raw.get("date") or "")),
    }


def extract(text: str) -> tuple:
    """Returns (entities, provider_used). Falls back to the rules if the AI cannot be used."""
    if llm.provider() == "openai":
        try:
            return _from_ai(llm.chat_json(EXTRACT_SYSTEM, (text or "")[:12000])), "openai"
        except llm.AIUnavailable as e:
            ent = rule_entities(text)
            ent["notice"] = "AI extraction was not available (" + str(e) + ") so simple rules were used."
            return ent, "demo"
    return rule_entities(text), "demo"
