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
