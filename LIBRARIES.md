# Libraries and AI tools

The submission has to list every library, dataset and AI tool, and what was AI-assisted (Art. 5.2). Each seat adds its own rows.

| What | Where | Why |
|---|---|---|
| Claude Code (Anthropic) | all code | The code in this repo was written at the event with AI coding agents, directed and reviewed by the team |
| gstack (github.com/garrytan/gstack), a set of skills for Claude Code | design and checks | Design variants, design review, a real browser for checking screens, code review. Used while building; nothing of it ships in the product |
| FFmpeg | sync, cutter, tools | Decoding, cutting, rendering |
| yt-dlp | tools/fetch_official_audio.py | Fetching the demo's songs from the official Global Records channel (rules Art. 9.1, on the organiser's word), channel checked per file. Not part of the running product |
| NumPy, SoundFile | tools, songbrain, cutter, sync | Audio arrays and files |
| OpenCV, PySceneDetect | sync | Shot detection, motion and colour measures of a clip |
| Pillow | sync/render.py | Draws the end card (brand and song credit) as a transparent PNG laid over the last seconds of a render, in a system font |
| librosa, SciPy | songbrain | Beat tracking, bar phase, sections, spectral features |
| FastAPI, Uvicorn, python-multipart, python-dotenv | api | HTTP server, uploads, reading .env |
| Jinja2 | api | The draft licence page |
| segno | api | QR code for the licence page |
| SQLite (Python standard library) | api | Sales |
| React, React Router, Vite, TypeScript, Vitest | web | The phone flow and the label console |
| Fontsource: Syne, Schibsted Grotesk | web | Fonts bundled with the app, no CDN |
| Claude (Sonnet 5.5) through the Claude Code command line in print mode (optional, `SYNC_NOW_LLM=cli`) | songbrain/llm_cli.py, songbrain/explain.py | What the model sees in the clip and one reason per song, from the brief, song data and clip frames. Frames with a face are not sent |
| Claude API through the `anthropic` Python SDK (optional, with a key) | songbrain/llm.py | The same request by API key. Not called so far |
| OpenCV, scikit-image | songbrain, sync | Reading frames; a face check that stops frames with a person being sent to a model |
| ElevenLabs forced alignment (optional, off without a key) | songbrain/lyrics.py | Word timings from lyrics. Not used so far |
| Claude, same backend as above (optional) | songbrain/assist.py, POST /api/assist/rules | Turns an artist's own words into proposed rule changes per category; validated, never applied by itself |
| Claude, same backend as above (optional) | songbrain/assist.py, POST /api/assist/caption | Three short post texts with hashtags for the brand; the credit line is written by code |
| Claude, same backend as above (optional) | songbrain/assist.py, POST /api/assist/lead-brief/{sale_id} | A summary, facts and questions for the label's partnerships team about a big campaign; nothing is sent |
| Claude, same backend as above (optional) | songbrain/assist.py, POST /api/assist/screen/{sale_id} | What an ad's frames show and which restricted categories are visible. Frames with a face are not sent |
| Claude, same backend as above (optional) | songbrain/assist.py, POST /api/assist/edits | Up to three style edits (pace, zoom, colour look, opening title, frame) for a montage, from its frames, measurements and song; validated against the renderer's values, never applied by itself. Frames with a face are not sent |
| ElevenLabs text to speech (model eleven_multilingual_v2, a Romanian voice from its voice library) | the presentation film only, not the app | The film's narration, from a script the team wrote. No song audio and no personal data was sent |
| Playwright (headless Chromium), FFmpeg, NumPy | the presentation film only, not the app | The film is an HTML page drawn frame by frame and encoded; its background music is synthesised in code |
