# AI tag suggestions

Decisions for [`Plans/ai-tags.md`](../../../Plans/ai-tags.md).

## 2026-12-22: first slice, how a suggestion lands, checks, and where amd64 is measured

**Decided:** 2026-12-22, by Matthew, in a `/resolve-open-questions` round. **Status:** accepted. Settles the plan's open questions 1, 2, 4 and 9 (#422).

**The questions and the answers:**

- **Q1. How big is the first slice?** Options: phases 1–3 first; all five in a row; phases 1–2 only. **Decided:** phases 1–3 (benchmark, server, web) first. The iPhone (phase 4) and bank-sync rows with your own tags as examples (phase 5) wait until Matthew says.
- **Q2. How does a suggestion land?** Options: review first; applied straight away and marked "suggested"; a setting choosing between the two. **Decided:** review first. A dimmed "suggested" chip is accepted or dismissed, and nothing is tagged until then, so reports never count a guess. Suggestions are stored apart from tags.
- **Q4. How is each phase checked?** Options: as the plan assumed; the same plus a live-model test tier. **Decided:** as assumed. Phase 1: accuracy, seconds per row and RAM, CPU-only, on arm64 and amd64. Phase 2: API tests against a stubbed model. Phase 3: a headless browser run. Then Matthew's look on his own instance after each release.
- **Q9. Where do the amd64 numbers come from?** Options: a manual GitHub Actions run; Matthew runs the script on his server; arm64 only. **Decided:** Claude runs the benchmark over SSH on the Unraid server (oh1-10-unraid, a Ryzen Threadripper 1950X), in Docker, CPU-only. Why: the numbers then come from real self-hosting hardware, not a shared CI runner. No Actions workflow is added for it.

**What it changes:** the plan's open questions 1, 2, 4 and 9 are struck. Phase 1 (#417) measures arm64 on this Mac and amd64 on the Unraid server instead of in a GitHub Actions run.

## 2026-12-22: the provider, the connections, what's sent, and what waits

**Decided:** 2026-12-22, by Matthew, in the second `/resolve-open-questions` round. **Status:** accepted. Settles the plan's open questions 3, 6, 7 and 8 (#422). All four confirm what the plan assumed.

- **Q3. What waits for later?** Options: as assumed; also suggest categories (a phase 6); bank-sync rows in the first slice. **Decided:** as assumed. The iPhone app (phase 4) and bank-sync rows with your own tags as examples (phase 5) come later. Suggesting categories is out of scope.
- **Q6. Where is the provider set?** Options: by the operator in `.env`; typed in Admin, with the key encrypted by `ENCRYPTION_KEY`; each user brings their own. **Decided:** by the operator, once per server, in `.env` (`AI_PROVIDER`, `AI_BASE_URL`, `AI_MODEL`, `AI_API_KEY`, added to `.env.example` with their sources). Admin shows them read-only, with a "Test connection" button. Why: the key never reaches the database, and it's the least to build.
- **Q7. Which connections?** Options: OpenAI-compatible plus Anthropic; OpenAI-compatible only; local models only. **Decided:** both kinds, over `httpx` with no new package. The OpenAI-compatible chat API covers OpenAI, OpenRouter, Mistral, Groq, Gemini's compatible endpoint, Ollama, llama.cpp and LM Studio. Anthropic's Messages API is the second kind.
- **Q8. What is sent to the model?** Options: description, amount and tag names; description and tag names only; those plus the date and the account's kind. **Decided:** a transaction's description and amount, and the names of your tags. Never account names, balances, other people's data or anything that identifies you. Phase 5 adds your past tagged descriptions as examples.

**What it changes:** the plan's open questions 3, 6, 7 and 8 are struck. Phase 2 (#418) is built on these as written.

## 2026-12-23: the benchmark's answer key, its numbers, and the default model

**Decided:** 2026-12-22 (the answer key) and 2026-12-23 (the default), by Matthew, during phase 1 (#417). **Status:** accepted. Settles the plan's open question 5 (#422).

**The answer key.** The plan said to score against the demo household's tagged transactions, but the demo has no tags, only 17 rows with plain names. Options: made-up bank rows with mixed tags; made-up rows with category names only; the demo's 17 rows. **Decided:** made-up bank rows with mixed tags. [`rows.json`](../../../apps/server/tools/ai_tags_bench/rows.json) has 179 invented rows in real bank-text shapes, with no real merchants or data. Each row has one main tag (one of the 13 default category names) and 0–1 extra tags (Reimbursable, Vacation, Kids, Pets; 42 in all).

**How it ran.** [`run.sh`](../../../apps/server/tools/ai_tags_bench/run.sh) ran each model in Ollama 0.40.25, CPU-only, capped at 4 CPUs. The arm64 runs were on this Mac (Docker); the amd64 runs were on the Unraid server (a Ryzen Threadripper 1950X), over SSH. The model saw only each row's description and amount and the 17 tag names, with temperature 0 and reasoning turned off. Peak memory is the Ollama container's cgroup peak. Docker on the Mac counts more against the container (about 2 GB more for the same model), so the amd64 figure is the one to plan with.

**The scores:** "Main tag right" means the one correct main tag and no other. "Main tag among suggestions" means the right one is among the chips shown, which is what review-first needs. Prompt v1 is the plan's wording, "most transactions get one or two tags". v2 asked for usually exactly one tag. v2 lowered main-tag accuracy for four of the five models and gave more unusable replies, so v1 stays.

| Model | Prompt | Machine | Main tag right | Main tag among suggestions | Extra tags: precision / recall | Exactly right | Bad replies | Seconds a row (median / p90) | Peak memory | Licence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| qwen3:8b | v1 | amd64, 4 CPUs | 73% | 84% | 93% / 60% | 68% | 1 | 10.09 / 12.72 | 5.8 GB | Apache |
| phi4-mini | v1 | amd64, 4 CPUs | 71% | 80% | 100% / 31% | 61% | 4 | 4.9 / 5.98 | 3.24 GB | MIT |
| qwen3:4b | v1 | amd64, 4 CPUs | 68% | 76% | 67% / 62% | 59% | 3 | 7.99 / 10.0 | 3.3 GB | Apache |
| granite4:3b | v1 | amd64, 4 CPUs | 68% | 77% | 81% / 40% | 57% | 4 | 4.49 / 5.5 | 2.61 GB | Apache |
| qwen3:1.7b | v1 | amd64, 4 CPUs | 32% | 51% | 57% / 57% | 27% | 5 | 2.81 / 3.61 | 2.07 GB | Apache |
| qwen3:8b | v1 | arm64, 4 CPUs | 73% | 84% | 93% / 60% | 68% | 1 | 2.41 / 3.08 | 6.76 GB | Apache |
| phi4-mini | v1 | arm64, 4 CPUs | 72% | 82% | 93% / 31% | 60% | 2 | 1.6 / 4.8 | 5.75 GB | MIT |
| qwen3:4b | v1 | arm64, 4 CPUs | 70% | 77% | 71% / 60% | 60% | 3 | 5.4 / 7.88 | 5.61 GB | Apache |
| granite4:3b | v1 | arm64, 4 CPUs | 66% | 78% | 90% / 40% | 57% | 2 | 1.17 / 3.7 | 4.55 GB | Apache |
| qwen3:1.7b | v1 | arm64, 4 CPUs | 34% | 51% | 61% / 60% | 28% | 1 | 1.22 / 3.99 | 1.96 GB | Apache |
| qwen3:8b | v2 | arm64, 4 CPUs | 69% | 86% | 74% / 76% | 63% | 2 | 4.7 / 12.78 | 6.93 GB | Apache |
| granite4:3b | v2 | arm64, 4 CPUs | 67% | 69% | 61% / 60% | 58% | 13 | 1.12 / 3.29 | 4.56 GB | Apache |
| phi4-mini | v2 | arm64, 4 CPUs | 67% | 76% | 86% / 60% | 61% | 11 | 1.02 / 1.3 | 5.79 GB | MIT |
| qwen3:4b | v2 | arm64, 4 CPUs | 63% | 63% | 68% / 67% | 57% | 6 | 1.88 / 2.09 | 5.68 GB | Apache |
| qwen3:1.7b | v2 | arm64, 4 CPUs | 40% | 45% | 48% / 60% | 35% | 11 | 0.69 / 0.9 | 3.1 GB | Apache |

**What the numbers say:**
- Accuracy is the same on both architectures (the same model at temperature 0); only speed and memory differ.
- Below about 3B parameters it isn't usable: qwen3 1.7B gets the main tag right a third of the time.
- From 3B to 8B the main tag is right about 70% of the time and among the suggestions about 80%. Most misses add a second main tag (Groceries and Shopping), which review-first turns into one extra chip to dismiss.
- Extra tags: phi4-mini rarely suggests a wrong one but finds about a third. qwen3 finds about 60%.

**The default (open question 5):** options were phi4-mini (about 4 GB), qwen3:8b (about 8 GB) and granite4:3b (about 3 GB). **Decided:** `phi4-mini` (MIT licence, 3.8B, 4-bit), the default local model for phase 2. **The hardware floor:** about 4 GB of free RAM and 4 CPU cores. That is 3.2 GB peak on amd64, about 5 s a row on a 2017 Threadripper's 4 cores, and 1.6 s on Apple Silicon. A machine below the floor uses a third-party provider, or `granite4:3b` (Apache 2.0, about 3 GB) set in `AI_MODEL`. Why: the best balance of accuracy and memory, and its suggestions are seldom wrong.

**What it changes:** open question 5 is struck. Phase 2 (#418) uses `phi4-mini` by default, and the setup guide states the 4 GB floor. Phase 1 is done.
