# AI Buddy — V8 Engine

A revival of my EMO-inspired desktop companion from September 2025. Buddy has an animated face, notes, tasks, timers and optional AI conversation. Version 8 starts with the recovered v7 source and aims to make it a useful everyday companion for 2027.

## Development build

Run `python3 buddy.py` with Python and Tkinter installed. Tested on macOS with Python 3.13.7.

Offline mode is the default. In Settings, select Ollama and an installed model, or OpenAI with a supported model and the OPENAI_API_KEY environment variable. Ollama connects to loopback only; OpenAI connects to the official API endpoint. Live model responses have not yet been qualified. The legacy Base URL setting is not used by the new provider adapter.

Run tests: `python3 -m unittest discover -s tests -v`.

Data defaults to `~/Library/Application Support/HB_Buddy`; use BUDDY_DATA_DIR to isolate test data. The recovered v7 source is preserved in Git history under tag v7.0-recovered. Original archives are untouched.

This is an early development build, not a release. Inherited tools still need a thorough audit. Plugin execution and automatic clipboard, folder and weather monitoring are disabled. See docs/V8_ROADMAP.md. Licensing remains to be established before release.
