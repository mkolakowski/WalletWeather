# AI tag suggestions, local or third-party

Tracking issue: #422

## Status

| Phase | Issue | State |
| --- | --- | --- |
| 1. Benchmark: which models tag well enough | #417 | Done 2026-12-23 (tooling, no release): 5 models on arm64 and amd64; default `phi4-mini` |
| 2. Server: providers and suggestions | #418 | Open |
| 3. Web: turn it on, review suggestions | #419 | Open |
| 4. iPhone: review suggestions | #420 | Open |
| 5. Bank-sync rows and your own tags as examples | #421 | Open |

Phase 1 done 2026-12-23: `apps/server/tools/ai_tags_bench/` scored qwen3 1.7B/4B/8B, phi4-mini and granite4:3b on 179 made-up bank rows, CPU-only at 4 CPUs, on this Mac (arm64) and the Unraid server (amd64). Main tag right about 70% from 3B up, among the suggestions about 80%. The table is on the [decision page](../docs/dev/decisions/ai-tags.md). Next: phase 2 (#418).

Sessions: may span — phase 1's numbers pick the default model before phase 2 is built, and each later phase ends with a release and your look on your own instance.

## Agents and tools

| Phase | Main session | Subagents | Why |
| --- | --- | --- | --- |
| 2. Server | Opus | Sonnet: the API tests once the response shape is set | A schema change, an outbound connection to a model, a privacy promise and the provider design. |
| 3. Web | Sonnet | Sonnet: the headless browser run with the API stubbed | Settings, an Admin section and chips, following existing patterns. |
| 4. iPhone | Sonnet | Sonnet: `/ios-ui-review` on the changed screens | The same review flow in the connected iPhone app. |
| 5. Bank-sync and examples | Opus | Sonnet: re-run the phase 1 benchmark | What the model is shown changes, which changes what leaves the server. |

## Open questions

Asked 2026-12-04; all four answered 2026-12-22:

1. ~~**How big is the first slice?**~~ Decided 2026-12-22 ([decision](../docs/dev/decisions/ai-tags.md)): phases 1–3 (benchmark, server, web) first; phases 4–5 wait until you say.
2. ~~**How does a suggestion land?**~~ Decided 2026-12-22 ([decision](../docs/dev/decisions/ai-tags.md)): review first. A dimmed "suggested" chip you accept or dismiss; nothing is tagged until you do, and suggestions are stored apart from tags.
3. ~~**What waits for later?**~~ Decided 2026-12-22 ([decision](../docs/dev/decisions/ai-tags.md)): as assumed. The iPhone app (phase 4) and bank-sync rows with your own tags as examples (phase 5) come later; suggesting categories is out of scope.
4. ~~**How is each phase checked?**~~ Decided 2026-12-22 ([decision](../docs/dev/decisions/ai-tags.md)): numbers for phase 1 (accuracy, seconds per row and RAM, CPU-only, arm64 and amd64), API tests against a stubbed model for phase 2, a headless browser run for phase 3, then your look after each release.

Asked later (6–9 answered 2026-12-22, 5 on 2026-12-23 from phase 1's numbers):

5. ~~**The default local model and the hardware floor.**~~ Decided 2026-12-23 ([decision](../docs/dev/decisions/ai-tags.md#2026-12-23-the-benchmarks-answer-key-its-numbers-and-the-default-model)): `phi4-mini` (MIT, 3.8B), about 4 GB of free RAM and 4 CPU cores; below that, a third-party provider or `granite4:3b`.
6. ~~**Where the provider is set.**~~ Decided 2026-12-22 ([decision](../docs/dev/decisions/ai-tags.md)): by the operator, once per server, in `.env` (`AI_PROVIDER`, `AI_BASE_URL`, `AI_MODEL`, `AI_API_KEY`), shown read-only in Admin with a "Test connection" button.
7. ~~**Which third-party providers.**~~ Decided 2026-12-22 ([decision](../docs/dev/decisions/ai-tags.md)): both kinds over `httpx`, no new package: the OpenAI-compatible chat API (OpenAI, OpenRouter, Mistral, Groq, Gemini's compatible endpoint, Ollama, llama.cpp, LM Studio) and Anthropic's Messages API.
8. ~~**What is sent to the model.**~~ Decided 2026-12-22 ([decision](../docs/dev/decisions/ai-tags.md)): a transaction's description and amount, and the names of your tags; never account names, balances, other people's data or anything identifying you. Phase 5 adds your past tagged descriptions as examples.
9. ~~**Where the amd64 numbers come from.**~~ Decided 2026-12-22 ([decision](../docs/dev/decisions/ai-tags.md)): Claude runs the benchmark over SSH on the Unraid server (oh1-10-unraid), in Docker, CPU-only; this Mac's Docker gives arm64. No Actions workflow.

## The plan

**Goal:** an imported or hand-added transaction that no auto-tag rule tagged gets a tag suggested by a language model, either one running on your own hardware or a third-party AI provider the operator chose. Off by default, opt-in per user, and the app works exactly as today when it's off or the model can't be reached.

**Hardware (from the 2026-12-04 discussion, to be measured in phase 1):** CPU-only is the baseline, so it runs on amd64 and arm64 (Raspberry Pi 5, mini PCs, Apple Silicon). Rough needs at 4-bit: a 1–2B model ~1.5–2 GB free RAM, a 3–4B model ~3–4 GB, a 7–8B model ~6–8 GB. An NVIDIA GPU (Linux or Windows WSL2) or AMD GPU (Linux) only makes it faster. Docker on a Mac can't use the Apple GPU, so a Mac that wants GPU speed runs Ollama natively and points `AI_BASE_URL` at it. A third-party provider needs no local hardware at all, which covers the smallest machines (a Raspberry Pi 4, an old NAS).

**Privacy:** `PRIVACY.md` promises nothing leaves the server unless the operator chooses. A local model keeps that as is. A third-party provider is the operator's choice (set in `.env`) *and* each user's (their opt-in names the provider and says what's sent). `PRIVACY.md` gains a section saying so, in phase 2.

**Out of scope:**
- Suggesting categories (open question 3).
- The standalone iPhone app (no server): it can't reach the server's model. Apple's on-device model could serve it later, as its own roadmap item.
- Changing or replacing auto-tag rules: rules stay the first pass.
- Any SDK or new Python package: both kinds of connection are plain HTTP through `httpx`, already pinned.
- Third-party logos: providers are named in text only.

### Phase 1: Benchmark: which models tag well enough

What changes:
- A script, `apps/server/tools/ai_tags_bench.py`, that takes the demo household's transactions with their tags as the answer key, asks a model for each one's tag (from the household's tag list) through the OpenAI-compatible API, and reports accuracy, seconds per row and peak memory.
- Runs CPU-only in Docker against two or three small local models (e.g. ~1.5B, ~3B, ~7B; picked from what's current, with licences checked: Apache 2.0 or MIT preferred over custom terms), on arm64 here and amd64 on the Unraid server over SSH (decided 2026-12-22).
- Optionally the same run against one third-party model for comparison, if you put a key in your own `.env` (never in the repo).
- The numbers and the chosen default model go on a decision page, `docs/dev/decisions/ai-tags.md`.

What you do: answer open questions 1–4 and 9; optionally add a third-party key to your `.env` for the comparison.

Done when: a table of accuracy, seconds per row and RAM for each model on arm64 and amd64 is on the decision page, with the default model and the hardware floor chosen (open question 5). No release: tooling only.

### Phase 2: Server: providers and suggestions

What changes:
- Provider settings read from `.env` (`AI_PROVIDER` = `off` | `openai-compatible` | `anthropic`, `AI_BASE_URL`, `AI_MODEL`, `AI_API_KEY`), listed in `.env.example` with where each value comes from; off by default.
- An optional `ollama` service in `docker-compose.yml` under a Compose profile (`docker compose --profile ai up`), with a healthcheck and a named volume for the models; `AI_BASE_URL` defaults to it.
- A `tag_suggestions` table (transaction, tag, provider, model, state: suggested / accepted / dismissed), `SCHEMA_VERSION` +1 with its migration.
- Suggestions made in the background after a CSV import or a hand-added transaction, only for rows the rules left untagged, in batches with a timeout. A model that's down or slow never blocks or fails the import; Admin shows the last error.
- Endpoints: list a user's suggestions, accept one (adds the tag), dismiss one; Admin: the provider's status and "Test connection". Each lands with its tests and its line in `test_security_guards.py`.
- A per-user setting, off by default; with a third-party provider it names the provider and what's sent.
- `PRIVACY.md` gains the AI section; `APP_VERSION` minor bump, changelog entry.

What you do: after the release, set `AI_PROVIDER` on your instance (and start the `ai` profile for a local model), turn it on for your user through the API or wait for phase 3.

Done when: API tests against a stubbed model (a fake `httpx` transport) pass for both kinds of provider, the happy path and the error paths (provider down, timeout, an answer that isn't one of your tags); the full test run passes; the release is out.

### Phase 3: Web: turn it on, review suggestions

What changes:
- Settings: "Suggest tags with AI" toggle (off by default) with a one-line footer saying which provider and what's sent.
- Admin: an AI section showing the provider, model and status, with "Test connection".
- Suggested tags as dimmed chips with accept and dismiss on the transaction lines, and a "Review suggestions" list after an import.
- `WEB_VERSION` bump, changelog entry.

What you do: after the release, turn it on, import a CSV and review what it suggests.

Done when: a headless browser run with the API stubbed shows the toggle, the Admin section and accepting and dismissing a chip; the release is out and you've looked.

### Phase 4: iPhone: review suggestions

What changes:
- The connected iPhone app shows suggested chips with accept and dismiss, and the Settings toggle. New states get their lines in `apps/ios/UITests/Screens.swift`; `UISourceTests` passes.
- `MARKETING_VERSION` bump, changelog entry; TestFlight upload with the before-and-after pictures.

What you do: try it from TestFlight.

Done when: `swift test` and `/ios-ui-review` on the changed screens pass; you've tried it on the phone.

### Phase 5: Bank-sync rows and your own tags as examples

What changes:
- Suggestions also for rows that arrive by bank sync (SimpleFIN, Plaid, Teller) and bank alert emails.
- The model is shown a handful of your past tagged transactions that look like the row, so it learns your way of tagging. The opt-in text says so.
- The phase 1 benchmark re-run with examples, to show the gain.

What you do: say whether examples may go to a third-party provider (they're your own past descriptions).

Done when: the benchmark shows the gain, the tests cover the new sources, the release is out.
