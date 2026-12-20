# AI-assisted coding note

## In short

I used **Claude Code** (Anthropic's coding agent) as a pair programmer. **The AI wrote most of the code; I made the architecture and design decisions.** When the AI got something wrong, I didn't just accept a fix: I asked why, checked it against the docs or a real test, and changed the design until I could defend every part of it. The current architecture is the result of that loop.

## Who did what

| The AI | Me |
|---|---|
| Wrote most of the code, tests and eval cases | Chose the architecture and the trade-offs |
| Read current API docs (OpenAI Realtime, MCP, Amazon Connect, AgentCore) | Set the constraints and decided what *not* to build |
| Ran the tests and the eval, generated the diagram | Ran the voice calls myself and found the real problems |
| Proposed options with pros and cons | Picked one, or pushed back and asked for something simpler |

## Decisions I made

- **The realtime model is the agent.** An earlier build of mine used an orchestration call per turn and had 4–7 seconds of silence. So I chose one speech-to-speech model that listens, reasons, calls tools and speaks.
- **No agent framework.** The tool loop is short. Plain Python keeps every line explainable, which matters more to me than a framework's abstractions.
- **Security boundaries.** The API key stays on the server, there is no browser data channel, session IDs come from the server only, and the model never passes order numbers or VINs.
- **Hard rules in code, judgement in the model.** Code enforces only the verification gate, the two-attempt limit and the forced handover on failure. Empathy, answers and escalation priority stay with the model.
- **AWS as the target**, with Amazon Connect for telephony. Every model call our agent makes goes through BMW's enterprise LLM platform. One MCP gateway sits in front of existing systems, so nothing is rebuilt.

## What I'd keep doing

- Ask the AI for options and trade-offs, then decide myself.
- Test the real thing, a voice call on my own machine, not only text-mode results.
- Make the AI verify facts against current docs, and say plainly what it couldn't verify.
- Keep a written list of known limits from day one, so the README tells the truth.
