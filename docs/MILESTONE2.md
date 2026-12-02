# Milestone 2: AI-Powered Medical Language Translation and Simplification

## The six modules

| Module | Code | What it does |
|---|---|---|
| 1. Medical language translation | `app/nlp/translator.py` | Translates the explanation into the patient's language. AI mode: any of the 23 languages. Offline demo mode: Hindi and Bengali. |
| 2. Terminology simplification | `app/nlp/simplifier.py` | Turns medical terms and abbreviations (TDS, hypertension, febrile...) into plain words. |
| 3. NLP processing engine | `app/nlp/nlp_engine.py` | Finds diseases, medicines (dose, how often, when, how long) and treatment instructions. |
| 4. Symptom explanation | `GET /ai/symptoms` | Searches the 10 symptom guides in the user's language. |
| 5. Multilingual knowledge base | `POST /ai/knowledge/seed`, `/ai/knowledge/translate`, `/content` | 20 guides in English, Hindi and Bengali, plus AI translation into the other 20 languages (saved, marked machine-translated). |
| 6. OCR | `app/nlp/ocr.py` | Reads text from an uploaded prescription photo or PDF. |

## Flow
Upload document -> OCR reads the text -> NLP finds medicines, diseases, instructions -> simplification -> translation -> patient sees the result.
Medicine names, doses and numbers are copied from the source and are never changed by the translation.

## Endpoints (all under /api/v1)
- `GET /ai/status`: which engine is active (AI or offline demo).
- `POST /ai/documents/{id}/read`: OCR plus extraction for an uploaded document.
- `POST /ai/extract`: extraction from pasted text.
- `POST /ai/{prescriptions|discharge-summaries|medical-reports}/{id}/explain?language=xx&refresh=false`: simple explanation in the patient's language (saved, so it is not translated twice).
- `POST /ai/translate`: free-text translation (AI mode only).
- `GET /ai/symptoms?q=&language=&topics=symptom|info|all`
- `POST /ai/knowledge/seed` (admin): load the 20 starter guides.
- `GET /ai/knowledge/coverage` (admin): guides per language.
- `POST /ai/knowledge/translate?language=xx` (admin): translate the missing guides into one language (needs the AI key).

## Settings (.env)
```
AI_PROVIDER=auto          # auto = use the AI when a key is set, otherwise offline demo mode
OPENAI_API_KEY=           # keep this secret; never commit it
OPENAI_MODEL=gpt-4o-mini  # use a model your key is allowed to use
```

## Limits to know
- Offline demo mode reads English prescriptions only and translates only into Hindi and Bengali.
- Scanned PDFs are not read; upload them as a photo. Handwriting is often misread, so OCR results are always shown for checking before saving.
- The starter health content is general awareness text; have a doctor review it before real use.
- Explanations are not medical advice, and each one carries a disclaimer.