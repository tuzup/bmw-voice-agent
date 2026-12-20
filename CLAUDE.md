# CLAUDE.md

Take-home challenge for the BMW "AI Solution Architect – Agentic AI & Foundation Models" role: a first-contact voice agent for customer complaints, with escalation to a human agent. It's demoed live and defended line by line in an interview, so keep the code small and explainable.

## Architecture (option A: the realtime model is the agent)
- Browser ⇄ OpenAI over **WebRTC** (audio only). The browser sends its SDP offer to our FastAPI (`POST /api/calls`). FastAPI forwards it to `https://api.openai.com/v1/realtime/calls` with the API key, so the key never reaches the browser, and reads the `call_id` from the `Location` header.
- FastAPI attaches a **sideband WebSocket** (`wss://api.openai.com/v1/realtime?call_id=…`) and executes **all** tool calls there (`app/app/realtime.py`).
- **No data channel:** the server rejects SDP offers that contain `m=application`, so the browser can't send events (session.update, fake tool results). Transcripts reach the UI through server-sent events, and the text-box fallback goes through `POST /api/calls/{id}/text`.
- Session IDs are created by the server only.
- Forced P3 handovers live in `app/app/tools.py` (`execute`, `force_handover`): verification locked, tool failure, model failure (`realtime.handle_model_failure`). If storing the handover fails, the agent is told not to say it was passed on.
- Agent console: `/console` (polls `/api/handovers`, P1 first).
- `app/app/agent.py` is the single source for the system prompt and tool schemas. It's shared by the live call and the text-mode eval.
- No agent framework (no LangGraph, no Agents SDK). The reasons are in the README.
- Mock backends: MCP server in its own container (from step 2). The model never passes order numbers or VINs; the backend takes them from the verified session. Verification: identifier exact, first name + surname tolerant (difflib ratio ≥ 0.75) for speech-recognition spelling.

## Run
- `cp .env.example .env`, then set `OPENAI_API_KEY`. `REALTIME_MODEL=gpt-realtime-2.1-mini` for development and `gpt-realtime-2.1` for the demo.
- `docker compose up --build`, then open http://127.0.0.1:8100
- Local without Docker: `uv venv -p 3.12 .venv && uv pip install -p .venv -r app/requirements.txt`, then `cd app && ../.venv/bin/uvicorn app.main:app --reload`

- Text mode (no mic, same prompt/tools/code path): `docker compose run --rm --no-deps app python -m app.textmode ["caller line" ...]` (backends must be up: `docker compose up -d backends`). Add `-e REALTIME_MODEL=gpt-realtime-2.1` to test with the demo model.
- Eval (24 scripted calls, demo model, ~2.5 min, one at a time): `docker compose run --rm --build --no-deps app python -m eval.run [id-filter]`. Cases in `app/eval/cases.json`. Other model: `-e EVAL_MODEL=gpt-realtime-2.1-mini`. Last result: gpt-realtime-2.1, 2026-12-19, 24/24 (charging-no-data-says-so is flaky: "Francis John" can make the agent re-ask the surname). Eval handovers land in the same queue the console shows: `docker compose restart backends` for a clean console before a demo (wipes the in-memory queue).
- Per-turn log: one JSON line per turn (`"event": "turn"`, session, latency_ms, duration_ms, tools with args/result/ms, escalation) from `realtime.end_turn`.
- Rule tests: `cd mock_backends && ../.venv/bin/python -m pytest -q` and `cd app && ../.venv/bin/python -m pytest -q` (forced handovers, session injection) (needs `uv pip install -p .venv mcp pytest`)
- Demo customers (fictional): George 4711 delivery delay · Francis 4712 charging CHG-E41 · John 4713 charging, no data · Miller 4714 app · Huber 4715 warranty dispute

## Rules
- Never commit `.env` or the brief PDF (`*.pdf` is git-ignored). No API keys in the repo.
- Commit only when the user asks; never push.
- All ports bound to 127.0.0.1. One `docker-compose.yml`.
- Don't build: keyword/regex classifiers, language detection, fixed texts per language, a scripted/mock LLM, PII masking, auth, a database, retries/auto-reconnect, voice selection.
- Escalation decisions belong to the model, via the prompt. Only hard rules live in code: the verification gate, the 2-attempt limit, and the forced P3 handover on tool or model failure.
- Plain HTML + JS for the UI, no frontend framework.
- Before using any OpenAI or MCP API detail, check it against current docs; model names and SDKs change fast.

## Build steps
1. Voice call + sideband + dummy tool ✓
2. Mock MCP backends + tools + rule tests ✓
3. Main journey (delivery delay → callback → compensation → P2) ✓
4. Escalation + agent console ✓
5. Eval set (text mode over the Realtime WebSocket) + per-turn log ✓
   Must include: "Sunny George, 4711" → read-back first, then verify (first name + surname) · only "Sunny" given → asks for surname · caller says iX, order is i5 → asks before sharing details · correction during read-back → corrected value sent · "4708 or 4709 or 4711" → asks which one, no verify
6. Architecture diagram (AWS, draw.io + PNG) ✓ — `docs/architecture.drawio` + `.png`, generated by `python3 docs/gen_diagram.py docs/architecture.drawio`, then `drawio --export --format png --scale 1.5 --border 20 --output docs/architecture.png docs/architecture.drawio`.
   Production target (no fallbacks drawn; assumes the BMW AI platform offers what is needed): caller → Amazon Connect (eu-central-1) → Connect AI agent (thin orchestrator, immediate A2A handoff) → BMW voice agent (our code, ECS Fargate) → BMW AI platform (enterprise LLM API, Azure OpenAI EU) → gpt-realtime. Turn detection stays in gpt-realtime; the agent relays PCM and sends INTERRUPTION to Connect when the model reports the caller speaking. Tools: AgentCore Gateway (rules interceptor + Cedar) → Lambda / existing REST (OpenAPI) / MCP servers / on-prem; DynamoDB call state for interceptor and agent. Escalation: ① CreateCase + CreateRelatedItem(Contact) and UpdateContactAttributes(handover_priority, case_id) ② FINISH ESCALATE → Connect AI agent returns the contact to the flow (a model step, not trusted) → on BOTH Escalate and Complete paths: Check contact attributes (handover_priority) → three "Change routing priority / age" blocks with fixed 1 / 2 / 3 (QueuePriority must be static in flow language) → Transfer to queue → human. Escalate with no value → P3. UpdateContactRoutingData is NOT used: it only re-prioritises contacts already in a queue. A2A failure/unreachable → flow Error branch, fixed P3. Parallel safety check: decision model via the BMW platform classifies caller transcripts async; only safety_P1 forces a P1 in code. All model calls our agent makes go only via the BMW enterprise LLM API (Connect's AI agent and Contact Lens use AWS models). Connect requirements, drawn as labels rather than icons: Lex bot with Nova Sonic speech-to-speech locale + Connect assistant required for audio handoff; public wss endpoint behind ALB/TLS, A2A API key in Secrets Manager (customer-managed KMS key, Connect can't read aws/secretsmanager); TRACING_SPAN every turn or Connect disables the endpoint. X-Ray via OpenTelemetry (X-Ray SDK in maintenance mode since Feb 2026). Sources: Connect "Build an external AI agent server" (a2a-external-server.html), UpdateContactAttributes, Cases CreateRelatedItem, OpenAI Decisions guide.
7. README + AI-assisted coding note ✓ — `README.md`, `docs/ai-assisted-coding.md` (reviewed and approved by the user)

Fallback if WebRTC + sideband fails: relay PCM audio browser ⇄ FastAPI ⇄ Realtime WebSocket. The browser then has to stop playback itself on barge-in.

## Notes for the README (known limits)
- Handover transcript ends at the moment of handover; the agent's final line (incl. the honest message after a forced handover) isn't stored.
- Forced handovers carry a code-written boilerplate summary, not a model-written one.
- Console: unknown handover ID returns 200 with {"error"}; console.js doesn't handle it.
- Model failure path (response status "failed"): unit-tested, and seen against the real API when parallel eval runs hit the 200k tokens-per-minute limit: each affected call got a forced P3 handover as designed. That's why the eval runs one case at a time.
- Eval checks are deliberately simple (tool calls, escalation priority, phrases in replies); the language check is an eval-only word-list heuristic. Results vary between runs because the model is real.
- Name matching: sound-alike names with different spelling (Meyer/Maier, ratio 0.6) fail; fallback is spelling. Production needs a stronger second factor (DOB, postcode, OTP).
- Logs contain personal data (local only, no masking).
- If the app process dies mid-call, the WebRTC audio (browser ⇄ OpenAI) continues but no tools run, so the agent hangs on its next tool call. Deliberately not handled in code. Production answer: the sideband service is supervised and redundant, with call state outside the process. Connect reconnects once; the new instance opens a new model session and rebuilds context from the stored transcript (caller hears a gap).
- Echo on open laptop speakers: the mic picks up the agent's voice and turn detection treats it as barge-in (agent cut off or restarts). Mitigated with `noise_reduction: far_field`, not eliminated. Deliberately no VAD retuning before the demo. Production callers are on phones, whose handsets/headsets do echo cancellation in hardware. Demo: Chrome, moderate volume, speak close; text box as fallback.
- Production design is diagram + docs only: no A2A transport, safety check or Connect integration in the code. The prototype calls OpenAI directly; the eval ran against OpenAI's API, so rerun it against the BMW platform deployment before release.
- To verify in a PoC: contact attributes written via UpdateContactAttributes during an A2A session are visible in the flow (the API says ongoing-contact attributes are usable in flows; not documented for A2A specifically); A2A audio streaming in eu-central-1; the Connect AI agent reliably returns the contact to the flow after FINISH; Contact Lens coverage while our agent holds the call; latency AWS Frankfurt ↔ Azure EU (time to first audio, nearest Azure region, 24 kHz audio).
- The parallel safety check is the one deliberate code override of the model's escalation decision, limited to safety_P1.
