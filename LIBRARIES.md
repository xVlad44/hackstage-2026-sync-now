# Libraries and AI tools

The submission has to list every library, dataset and AI tool, and what was AI-assisted (Art. 5.2). Each seat adds its own rows.

| What | Where | Why |
|---|---|---|
| Claude Code (Anthropic) | all code | The code in this repo was written at the event with AI coding agents, directed and reviewed by the team |
| FFmpeg | sync, cutter, tools | Decoding, cutting, rendering |
| NumPy, SoundFile | tools, songbrain, cutter, sync | Audio arrays and files |
| OpenCV, PySceneDetect | sync | Shot detection, motion and colour measures of a clip |
| librosa, SciPy | songbrain | Beat tracking, bar phase, sections, spectral features |
| FastAPI, Uvicorn, python-multipart, python-dotenv | api | HTTP server, uploads, reading .env |
| Jinja2 | api | The draft licence page |
| segno | api | QR code for the licence page |
| SQLite (Python standard library) | api | Sales |
| React, React Router, Vite, TypeScript, Vitest | web | The phone flow and the label console |
| Fontsource: Bricolage Grotesque, Instrument Sans, IBM Plex Mono | web | Fonts bundled with the app, no CDN |
| Claude API through the `anthropic` Python SDK (optional, off without a key) | songbrain/llm.py | Richer match reasons from the brief, song data and clip frames. Not called so far |
| OpenCV, scikit-image | songbrain, sync | Reading frames; a face check that stops frames with a person being sent to a model |
| ElevenLabs forced alignment (optional, off without a key) | songbrain/lyrics.py | Word timings from lyrics. Not used so far |
