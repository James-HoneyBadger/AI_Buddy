# V8 Engine — 2027 roadmap

## Foundation

Keep Buddy's original character and animated face. Make the application dependable, private and useful before expanding it. Local-first; cloud access is explicit. Keep credentials out of source, logs and exports.

1. Audit inherited code, especially arithmetic limits, profile paths, file access, memory, network requests, Tk callbacks, thread safety and shutdown. Establish repeatable unit and desktop tests. Move blocking actions off the UI thread. Disable unqualified features rather than claim they work.
2. Qualify offline notes, tasks, timers and workspaces. Test local Ollama and optional OpenAI against controlled inputs; add model discovery, timeout/cancellation and clear connection status. Separate conversational context from user-approved durable memory.
3. Improve the original animated face, accessibility, muted light theme, compact companion mode and settings. Retain Buddy's friendly personality.
4. Add clear opt-in permissions for clipboard, folder watching, microphone, screen capture, network and plugins. Model responses must never authorize actions. Require explicit approval for consequential actions and local audit records. Keep plugins disabled until reviewed.
5. Provide searchable local memory, export/delete, retention controls and tested backups. Consider optional read-only HB Continuum and HB Sentinel integration using documented interfaces, then HB Link and development status. No automatic email or device changes.
6. Explore local voice recognition and speech output. Cloud transcription requires explicit consent. Package macOS first, then qualify Linux and Windows; review licensing and dependencies before a versioned public release.

## Release gate

Clean startup/shutdown, passing tests, no unsolicited network or microphone use, no secret leakage, responsive UI, working offline tasks, explicit model/provider controls, tested permission boundaries, exportable local data and preserved v7 history.
