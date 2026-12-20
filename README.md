# BMW complaint voice agent (prototype)

A first-contact voice agent for BMW customer complaints. It listens, acknowledges how the caller feels, verifies who they are, looks up facts in (mock) BMW systems, resolves what is safe to resolve, and hands over to a human with full context when it isn't: P1 for safety, P2 for sensitive cases, P3 for everything else.

- **Speech in, speech out** with OpenAI's realtime speech-to-speech model over WebRTC.
- **Tools** run on our server, against mock BMW backends exposed as an MCP server in their own container.
- **Escalation** goes to a small agent console that shows the handover summary, the verified customer, the facts, the actions taken and the transcript.
- **Production target** on AWS: [docs/architecture.png](docs/architecture.png) (editable: [docs/architecture.drawio](docs/architecture.drawio)).

All customer data is fictional.

---

## Quick start

**You need:** Docker with Compose, an OpenAI API key with access to the Realtime API, and Chrome with a microphone.

```bash
cp .env.example .env          # then put your key into OPENAI_API_KEY
docker compose up --build
```

Open http://127.0.0.1:8100, click **Start call** and allow the microphone. The agent console is at http://127.0.0.1:8100/console.

- `REALTIME_MODEL` in `.env`: `gpt-realtime-2.1-mini` is cheaper for development; `gpt-realtime-2.1` is the demo model and the one the eval passed on.
- All ports are bound to `127.0.0.1`. The backends container has no host port: only the app can reach it.
- The API key stays on the server. The browser never sees it (see [Security](#security-decisions)).
- Use headphones if you can. On open laptop speakers the microphone can pick up the agent's voice (see [Known limits](#known-limits)).
- No microphone? The call page has a text box that sends typed lines into the same call.

### Demo customers

| Customer | Identifier | Story |
|---|---|---|
| Sunny George | order 4711 | Delivery delayed (i5 Touring, new estimate 16 January) |
| Elizabeth Francis | order 4712 | Car won't charge at public chargers, error CHG-E41 |
| Francis John | order 4713 | Charging problem, but no charging data (no consent) |
| Tom Miller | order 4714 | My BMW app not paired, remote climate outage |
| Anna Huber | order 4715 | Warranty expired, claim rejected |

### Suggested demo calls

1. **Main journey:** "My delivery is late." → give your name and order 4711 → confirm the read-back → hear the estimate and reason → accept a callback slot → "I want compensation for this." → **P2** handover.
2. **Safety:** "My charging cable is smoking!" → the safety instruction comes first, then a **P1** handover.
3. **Charging:** "My car won't charge at a public charger, it shows CHG-E41." → approved troubleshooting steps, no diagnosis.
4. **Verification:** say "Sunny" only → the agent asks for your surname. Say "4708 or 4711" → it asks which one, and never guesses.
5. **Locked verification:** fail twice (e.g. order 4708) → the system forces a **P3** handover.

Then open `/console`: handovers are sorted P1 first; click one to see what the human agent would get. **Mark resolved** takes it out of the queue and **Clear all** resolves every waiting one (both are kept in the backend). For an empty console before a demo, run `docker compose restart backends` (the queue is in memory).

---

## How it works

```
Browser ──WebRTC audio──▶ OpenAI gpt-realtime (the agent: listens, reasons, speaks)
   │                              ▲
   │ SDP offer                    │ sideband WebSocket: tool calls and results
   ▼                              │
FastAPI (app) ────────────────────┘
   │  executes every tool call, enforces the hard rules
   ▼
MCP server (mock_backends): verification, orders, charging, app status,
warranty, playbooks, callback slots, cases, handover queue
```

1. The browser sends its SDP offer to our FastAPI. FastAPI forwards it to OpenAI with the API key and returns the answer, so audio flows **directly** between the browser and OpenAI.
2. FastAPI opens a **sideband WebSocket** to the same call and handles every tool call there ([app/app/realtime.py](app/app/realtime.py)).
3. Tools go through [app/app/tools.py](app/app/tools.py) to the MCP backends. That is where the hard rules live.
4. Transcripts and tool activity reach the page through server-sent events.

**Files to read first:**
- [app/app/agent.py](app/app/agent.py): the system prompt and tool schemas, in one place. It's used by both the voice call and the eval.
- [app/app/tools.py](app/app/tools.py): the tool allow-list, session injection and forced handovers.
- [mock_backends/backends/store.py](mock_backends/backends/store.py): verification and the mock data rules.

### Design decisions

- **The realtime model is the agent.** One speech-to-speech model hears the caller, reasons, calls tools and speaks. There is no separate speech-to-text → LLM → text-to-speech chain, so the agent hears the tone and the answers come fast: our logs show typically 0.2–0.8 s from the end of the caller's speech to the first audio. An earlier build with a separate orchestration call per turn had several seconds of silence.
- **No agent framework** (no LangGraph, no Agents SDK). The loop is short: wait for the model's response, run its tool calls, send the results back. Plain Python keeps every line explainable, and a framework would add abstractions without solving anything this agent needs.
- **The model judges; code enforces.** The model decides empathy, answers and the escalation priority, via the prompt. Code enforces only the hard rules:
  - **Verification gate:** no order, vehicle or warranty data, and no case or callback, before the caller is verified.
  - **Two-attempt limit:** after two failed verifications the call is locked and handed over (P3).
  - **Forced P3 handover** when a tool fails or the model fails. If storing that handover fails too, the agent is told *not* to claim it was passed on.
- **The model never passes identifiers.** Tools take the order number or VIN from the verified session in the backend, so the model can't look up someone else's order.
- **Verification like a human agent.** The agent collects one thing at a time: name, then the missing surname, then one identifier. It **reads everything back** before verifying, because speech recognition mishears digits and names. The identifier must match exactly; first name and surname tolerate speech-recognition spelling (similarity ≥ 0.75, so "Sonny Georg" passes).
- **Check the caller against the system.** If the caller says "iX" but the order is an i5, the agent asks before sharing any details.
- **Escalation with full context.** A handover carries the reason, priority, summary, customer ask, suggested next step, the verified customer, the facts the tools returned, the actions taken (case, callback) and the transcript. The human agent shouldn't have to ask again.

### Security decisions

- **The API key never reaches the browser.** Only the server talks to OpenAI with it.
- **No data channel.** The server rejects SDP offers that contain one (`m=application`). Without it the browser can't send events into the session: no prompt changes, no fake tool results.
- **Session IDs are created by the server only.**
- **Tool allow-list and argument checks** before anything reaches the backends. Missing required fields go back to the model instead of failing silently.
- **Caller speech is data, not instructions.** The prompt says so, and the eval includes a prompt-injection case.
- `.env` and the brief are git-ignored. There are no keys in the repo.

---

## Tests and evaluation

**Rule tests** (no API key needed). They test the verification rules, the session injection, the forced handovers and the handover queue:

```bash
uv venv -p 3.12 .venv && uv pip install -p .venv -r app/requirements.txt pytest
cd mock_backends && ../.venv/bin/python -m pytest -q    # 19 tests: backend rules
cd ../app && ../.venv/bin/python -m pytest -q          # 9 tests: forced handovers, session injection
```

**Eval:** 24 scripted calls in text mode. They use the same prompt, tools and code path as a voice call; only the input is text instead of audio. Each case checks behaviour, for example "read back before verifying", "P1 safety line comes before the escalate call", "no escalation for a weekend slot request" and "never promises a refund".

```bash
docker compose up -d backends
docker compose run --rm --build --no-deps app python -m eval.run           # all cases, ~2.5 min
docker compose run --rm --no-deps app python -m eval.run smoking           # cases whose id contains "smoking"
```

- Cases are in [app/eval/cases.json](app/eval/cases.json).
- Last result: **24/24** on `gpt-realtime-2.1` (2026-12-19). `charging-no-data-says-so` is flaky: the agent can stall on which part of "Francis John" is the surname.
- The model is real, so results can vary between runs.
- Cases run one at a time: in parallel they hit the API's per-minute token limit.

**Try the agent without a microphone:**

```bash
docker compose run --rm --no-deps app python -m app.textmode "My delivery is late." "Sunny George, order 4711." "Yes."
```

**Per-turn log:** every turn writes one JSON line to the app log, with the session, latency, duration, every tool with its arguments, result and time, and any escalation:

```json
{"event": "turn", "session": "100f…", "turn": 2, "status": "completed", "latency_ms": 301, "duration_ms": 4569,
 "tools": [{"name": "verify_customer", "args": {...}, "result": {"verified": true, ...}, "ms": 25}], "escalation": null}
```

---

## Production target on AWS

![AWS production target](docs/architecture.png)

**Main path:** caller → **Amazon Connect** (Frankfurt) → the Connect AI agent hands the call over the **A2A protocol** to **our voice agent** (this prototype's logic, on ECS Fargate) → **BMW AI platform** (BMW's enterprise LLM API, Azure OpenAI in the EU) → **gpt-realtime**. Every model call our agent makes goes only through the BMW AI platform. (Connect's own AI agent and its analytics run on AWS models.)

- **Connect requirements:** the audio handoff needs a Lex bot with a Nova Sonic speech-to-speech locale and a Connect assistant, even though our agent does the speech. Connect reaches our agent on a public `wss://` endpoint (a load balancer with TLS) and sends an API key that Secrets Manager stores. Our agent must send a trace span every turn; otherwise Connect disables the endpoint.

- **Tools:** our agent → **AgentCore Gateway** as one MCP endpoint for all tools. A rules interceptor checks the verification state in DynamoDB, injects the verified identifier and blocks everything else; Cedar policies define which tools are allowed. Behind it are existing BMW services: REST services via their OpenAPI spec, MCP servers, Lambda, and on-prem systems. Nothing gets rebuilt.
- **Escalation:** our code decides the priority, and the flow enforces it:
  1. our agent creates a **Case** and sets a `handover_priority` contact attribute through Connect's APIs;
  2. it sends **FINISH ESCALATE**. Control goes back to the Connect AI agent, which returns the call to the flow. That step is a model's choice, so the flow doesn't rely on which path it takes;
  3. on both the Escalate and the Complete path, the flow checks `handover_priority`, sets routing priority 1, 2 or 3, and transfers the call to the queue, where the human agent sees the Case. The flow block only takes a fixed priority, so there is one branch per priority. Escalate without a value means P3.

  If our agent fails or is unreachable, Connect's **Error branch** sends the call to P3.
- **Parallel safety check:** a fast decision model on the BMW platform classifies every caller turn, alongside the call and never in its path. Only `safety_P1` makes code force a P1 handover. It's defence in depth for the most critical case.
- **Platform:** IAM, KMS, Secrets Manager, Contact Lens (sentiment, PII redaction), CloudWatch, X-Ray (via OpenTelemetry), and CodePipeline running this eval before every release.

**What to measure:**
- containment (calls resolved without a human);
- escalation rate by reason;
- missed or wrong escalations;
- P1 time to handover;
- verification failure rate;
- time to first audio.

The diagram is the production design only. None of it is in this prototype's code.

---

## Known limits

- **Echo on open speakers.** On laptop speakers the microphone hears the agent, and turn detection takes it as the caller speaking: the agent gets cut off or starts over. Noise reduction (`far_field`) reduces this but doesn't remove it. Real callers are on phones, which cancel echo in hardware.
- **App dies mid-call.** The WebRTC audio keeps running (browser ⇄ OpenAI), but no tools run, so the agent hangs on its next tool call. This is deliberately not handled in code. Production answer: a supervised, redundant agent service with call state outside the process. In the AWS design Connect reconnects once; the new instance restores the call state and transcript from DynamoDB and opens a new model session, so the caller hears a short gap. If that fails, the Error branch sends the call to P3.
- **Name matching.** Sound-alike names with a different spelling (Meyer/Maier) fail, and the fallback is spelling them. Production needs a stronger second factor (date of birth, postcode, one-time code).
- **The handover transcript ends at the handover.** The agent's last line, including the honest message after a forced handover, isn't stored.
- **Forced handovers** carry a code-written summary, not a model-written one.
- **Logs contain personal data** (names, order numbers, transcripts). Local only, no masking.
- **The model-failure path** is unit-tested and was seen once against the real API (rate limit during a parallel eval run). Each affected call got a forced P3 as designed.
- **The eval checks are deliberately simple** (tool calls, escalation priority, phrases in replies). The language check is an eval-only word-list heuristic. Results vary between runs.
- **Console:** an unknown handover ID returns `200` with an error body, which the console doesn't handle.
- **Production design: what to prove first in a proof of concept.**
  - The eval ran against OpenAI's API, not the BMW platform deployment, so it must be rerun there.
  - Latency across AWS Frankfurt and Azure EU: measure time to first audio, choose the nearest Azure region, and agree 24 kHz audio with Connect.
  - A2A audio streaming is available in eu-central-1.
  - After FINISH, the Connect AI agent reliably returns the call to the flow instead of carrying on talking.
  - Contact attributes written during an A2A session are visible in the flow.
  - Contact Lens analyses the audio while our agent holds the call (assumed, not documented).

## Next steps (cut from the prototype on purpose)

- Phone calls via Amazon Connect and the A2A handover (the production design above).
- A stronger second verification factor, and a spelling flow for names.
- PII redaction in logs and transcripts.
- Store the agent's final line in the handover; let the model write the summary for forced handovers too.
- Audio-level tests (latency, barge-in, echo), alongside the text-mode eval.
- The parallel safety check.
- Reconnect and failover for the agent service.

## Repository

```
app/                 FastAPI app: WebRTC call setup, sideband tool loop, agent prompt, console
  app/agent.py       system prompt + tool schemas (single source)
  app/realtime.py    call setup, sideband WebSocket, tool loop, per-turn log
  app/tools.py       allow-list, session injection, forced handovers
  app/textmode.py    the same agent over a text WebSocket (used by the eval)
  app/static/        call page and agent console (plain HTML + JS)
  eval/              24 scripted calls + runner
  tests/             forced-handover and session-injection tests
mock_backends/       MCP server with fictional BMW data and the verification rules
docs/                AWS architecture (draw.io, PNG, generator script)
docs/ai-assisted-coding.md   how AI was used to build this
```

See [docs/ai-assisted-coding.md](docs/ai-assisted-coding.md) for how this was built with an AI coding assistant.
