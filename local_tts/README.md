# Local Indic-Speak service

This optional service runs AI4Bharat / Bodhan AI Indic-Speak on your own development computer. It is separate from the main Swasthya Sahayak FastAPI server and is **not deployed to Vercel**.

## Before installing

1. Create or sign in to a Hugging Face account.
2. Open https://huggingface.co/bodhan-ai/indic-speak and accept/request access to the gated model.
3. Create a Hugging Face access token with read permission.
4. Make sure your computer has enough RAM and preferably a supported NVIDIA GPU. The full model download is about 6.6 GB; inference also needs additional memory.

## Install and run (Windows PowerShell)

Open a terminal in the project root:

```powershell
py -m venv .venv-tts
.\.venv-tts\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r local_tts/requirements.txt
$env:HF_TOKEN = "hf_your_read_token"
cd local_tts
uvicorn server:app --host 127.0.0.1 --port 8765
```

Keep this terminal open. The first warmup downloads the model and loads it; this can take time. In a second terminal, run `Invoke-RestMethod -Method Post http://127.0.0.1:8765/warmup` (PowerShell) or `curl -X POST http://127.0.0.1:8765/warmup` (macOS/Linux). Do not commit your Hugging Face token or put it in the repository.

For macOS/Linux, create and activate a virtual environment, install the same requirements, export `HF_TOKEN`, then run:

```bash
cd local_tts
uvicorn server:app --host 127.0.0.1 --port 8765
```

## Connect it to Swasthya Sahayak

The main app's `/api/v1/ai/speech` endpoint proxies to `http://127.0.0.1:8765/synthesize`. Start the normal Swasthya Sahayak backend as usual in a second terminal. The browser tries Indic-Speak first and automatically falls back to the device's installed speech voice if the local model service is unavailable.

Check service status at http://127.0.0.1:8765/health.

## Languages and voice defaults

The local service maps the app's 23 language codes to the speaker names published in the Indic-Speak model card. These are starter defaults, not a claim that every language has production-level quality. The model card labels 13 languages production and 10 preview; test pronunciation and audio quality with native speakers before using it for patient-facing medical instructions.

## Important

- The model is gated: accept the Hugging Face conditions and use your own read token.
- The first request downloads the model weights (about 6.6 GB) and may take several minutes.
- This is local development only. Do not expose this service to the public internet.
- The Indic Open Model License requires attribution and includes conditions for operating a hosted API for third parties. Review the full model and upstream component licenses before any public deployment.
- Always verify medicine names, dosages, timings and warnings against the original prescription. Speech synthesis must never change the underlying medical text.

Attribution: Built with Indic-Speak from Bodhan AI / AI4Bharat.
