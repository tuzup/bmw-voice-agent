"""Settings from environment variables (.env via docker compose)."""

import os

OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")
# Mini during development (cheaper), full model for the demo: set in .env.
REALTIME_MODEL = os.environ.get("REALTIME_MODEL", "gpt-realtime-2.1-mini")
TRANSCRIBE_MODEL = os.environ.get("TRANSCRIBE_MODEL", "gpt-transcribe")
VOICE = "marin"
REASONING_EFFORT = os.environ.get("REASONING_EFFORT", "low")  # minimal | low | medium | high

MCP_URL = os.environ.get("MCP_URL", "http://backends:8000/mcp")

OPENAI_CALLS_URL = "https://api.openai.com/v1/realtime/calls"
OPENAI_HANGUP_URL = "https://api.openai.com/v1/realtime/calls/{call_id}/hangup"
OPENAI_SIDEBAND_URL = "wss://api.openai.com/v1/realtime?call_id={call_id}"
