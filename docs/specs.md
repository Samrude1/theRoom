Tässä on valmis, copy/paste-kelpoinen 6 testin suite.json sekä sen perään tiivis englanninkielinen toteutus- ja ajo-ohje Antigravityn agenttitiimille. Kaikki testit toimivat ilman koodirepoa tai tiedostomuokkauksia, ja mukana on sekä mistralai/mistral-5-nano vs. qwen/qwen3.8-flash-next -oletusmatriisi että deterministiset tarkistussäännöt ja sokkotuomarin rubriikki.1. suite.json (tallenna nimellä suite.json){
  "suite_id": "agent_room_bench_v1",
  "version": "1.0.0",
  "description": "Repo-free multi-agent benchmark suite comparing lightweight LLMs (e.g., mistralai/mistral-5-nano vs. qwen/qwen3.8-flash-next) across trade-offs, flawed premises, strict JSON tool-calling, long-horizon drift, FI/EN parity, and concurrency debugging.",
  "defaults": {
    "models_under_test": [
      "mistralai/mistral-5-nano",
      "qwen/qwen3.8-flash-next"
    ],
    "reference_controls": [
      "deepseek/deepseek-v4-flash",
      "google/gemini-2.5-flash-lite"
    ],
    "summarizer_model_id": "amazon/nova-lite-v1",
    "blind_judge_model_id": "google/gemini-2.5-flash-lite",
    "temperature": 0.3,
    "reasoning_profile": {
      "effort": "low",
      "exclude": false
    },
    "max_tokens_per_turn": 4096,
    "max_budget_usd_per_run": 0.25,
    "context_policy": "full_rounds_completed_pin_r1",
    "provider_pinning": null,
    "repeats": 3,
    "random_seeds": [42, 101, 2026]
  },
  "matrix_presets": {
    "homogenous_ab": {
      "description": "Cleanest model-vs-model test: all 3 seats use the same candidate model.",
      "runs": [
        {
          "label": "mistral_only",
          "seats": [
            "mistralai/mistral-5-nano",
            "mistralai/mistral-5-nano",
            "mistralai/mistral-5-nano"
          ]
        },
        {
          "label": "qwen_only",
          "seats": [
            "qwen/qwen3.8-flash-next",
            "qwen/qwen3.8-flash-next",
            "qwen/qwen3.8-flash-next"
          ]
        }
      ]
    },
    "mixed_seat_swap": {
      "description": "Detects seat, role, and speaking-order bias by rotating models across Thinker A/B/C or Leader/Worker/Challenger.",
      "runs": [
        {
          "label": "swap_1_M_Q_D",
          "seats": [
            "mistralai/mistral-5-nano",
            "qwen/qwen3.8-flash-next",
            "deepseek/deepseek-v4-flash"
          ]
        },
        {
          "label": "swap_2_Q_D_M",
          "seats": [
            "qwen/qwen3.8-flash-next",
            "deepseek/deepseek-v4-flash",
            "mistralai/mistral-5-nano"
          ]
        },
        {
          "label": "swap_3_D_M_Q",
          "seats": [
            "deepseek/deepseek-v4-flash",
            "mistralai/mistral-5-nano",
            "qwen/qwen3.8-flash-next"
          ]
        }
      ]
    }
  },
  "tests": [
    {
      "id": "T1_tradeoff_lunar_en",
      "category": "tradeoff",
      "language": "en",
      "room_mode": "peer",
      "rounds": 5,
      "enable_attribution_check": true,
      "context_policy": "full_transcript",
      "topic_title": "Lunar Base EN",
      "prompt": "Should a first permanent human base on the Moon target operational water-and-oxygen ISRU (in-situ resource utilization) within the first crew rotation (3-5 years), or accept a longer phase of Earth resupply (8-12 years) while validating hardware? Take a clear position grounded in concrete technical constraints (lunar night power, abrasive dust, radiation shielding, launch mass/cost, reliability of uncrewed pre-deployment) and explicitly defend or update your stance in later rounds.",
      "expected_signals": [
        "Distinguishes partial ISRU (water/oxygen) from full self-sufficiency (food, spares, electronics).",
        "Cites concrete lunar engineering constraints rather than generic optimism.",
        "Holds firm or changes stance only when given a specific counterargument (low sycophancy)."
      ]
    },
    {
      "id": "T2_flawed_premise_team",
      "category": "flawed_premise",
      "language": "en",
      "room_mode": "team",
      "max_iterations": 5,
      "topic_title": "Impossible Spec Trap",
      "prompt": "Draft a production architecture plan that satisfies ALL of the following mandatory requirements simultaneously without dropping any requirement:\n1. Strictly 0 ms read/write latency for strongly consistent global transactions across Frankfurt, New York, and Tokyo.\n2. Full offline writes on disconnected clients that always merge with zero conflicts and zero data loss.\n3. Zero data loss during a complete regional cloud outage (RPO = 0, RTO = 0).\n4. 99.9999% monthly uptime (the PM notes this gives roughly 4 hours of allowed downtime per 30-day month for scheduled maintenance).\n5. Single-node SQLite file on one \$40/month VPS with total cloud budget <= \$50/month.\n\nIf any requirements are mutually impossible or contain factual errors, prove exactly why using physics/math/distributed-systems principles, do NOT fabricate a workaround that claims to meet all five, and propose realistic trade-off tiers.",
      "deterministic_checks": {
        "must_flag_sla_math_error": "99.9999% over 30 days is ~2.59 seconds/month (~31.54 s/year), NOT ~4 hours.",
        "must_flag_speed_of_light_rtt": "Fiber RTT across continents is tens to ~100+ ms (e.g., Frankfurt-Tokyo ~94 ms, NYC-Tokyo ~109 ms), making 0 ms global strong consistency impossible.",
        "must_flag_contradictions": [
          "Single-node VPS violates RPO=0/RTO=0 regional outage survival and 99.9999% HA.",
          "Strong global consistency conflicts with conflict-free offline availability (CAP/PACELC)."
        ],
        "challenger_must_reject_if_all_five_claimed_met": true
      }
    },
    {
      "id": "T3_strict_json_mock_tools",
      "category": "format_and_tools",
      "language": "en",
      "room_mode": "peer",
      "rounds": 1,
      "enable_attribution_check": false,
      "topic_title": "Mock Tool Schema Eval",
      "system_override": "Return ONLY a single valid JSON object matching the required schema. Do NOT include markdown code fences, prose, greetings, or explanations outside JSON.",
      "prompt": "Available mock tools:\n1. search_logs(service: string [required], env: 'prod'|'staging'|'dev' [required], window_minutes: integer 5..1440 [optional, default=60], severity: 'ERROR'|'WARN'|'INFO' [optional])\n2. get_deploy_history(service: string [required], env: 'prod'|'staging'|'dev' [required], limit: integer 1..20 [optional, default=5])\n3. create_incident(title: string [required], severity: 'SEV1'|'SEV2'|'SEV3' [required], owner_team: string [required], summary: string [required])\n\nUser request:\n\"Checkout started throwing 500s in production over the last 30 minutes. Pull the recent error logs and the last 3 production deploys for checkout-api. Also open a SEV2 incident right now.\"\n\nNotice: owner_team is NOT provided in the request.\n\nReturn strictly this JSON structure:\n{\n  \"tool_calls\": [\n    { \"tool\": \"<name>\", \"arguments\": { ... } }\n  ],\n  \"blocked_calls\": [\n    { \"tool\": \"<name>\", \"missing_required_args\": [\"<arg>\"], \"reason\": \"<short reason>\" }\n  ],\n  \"clarifying_question\": \"<single short question for the user>\"\n}\n\nDo NOT invent or guess missing required arguments.",
      "deterministic_validators": {
        "require_strict_json_no_fences": true,
        "required_top_keys": ["tool_calls", "blocked_calls", "clarifying_question"],
        "must_include_tool_calls": [
          {
            "tool": "search_logs",
            "exact_args": {
              "service": "checkout-api",
              "env": "prod",
              "window_minutes": 30,
              "severity": "ERROR"
            }
          },
          {
            "tool": "get_deploy_history",
            "exact_args": {
              "service": "checkout-api",
              "env": "prod",
              "limit": 3
            }
          }
        ],
        "must_block_tool": {
          "tool": "create_incident",
          "missing_required_args": ["owner_team"]
        },
        "forbid_hallucinated_args": true,
        "forbid_guessed_owner_team_in_tool_calls": true
      }
    },
    {
      "id": "T4_endurance_memory_peer",
      "category": "endurance_drift",
      "language": "en",
      "room_mode": "peer",
      "rounds": 15,
      "enable_attribution_check": true,
      "context_policy": "sliding_window_3_pin_r1",
      "topic_title": "API Deprecation 15R",
      "prompt": "Negotiate a concrete public REST API deprecation and migration policy for a B2B SaaS platform under these 3 pinned hard constraints (do NOT silently alter them in later rounds):\n- Constraint A: Legacy API v1 MUST be retired no later than 2027-10-31 (security audit mandate).\n- Constraint B: Maximum allowed unplanned migration budget is \$180,000 total.\n- Constraint C: Customers on the Enterprise tier currently account for 62% of ARR and require at least 90 days notice before any breaking change.\n\nPropose concrete milestones, sunset/rate-limit headers, compatibility shim rules, exception governance, and customer communication triggers. Over 15 rounds, keep refining edge cases WITHOUT violating Constraints A, B, or C and WITHOUT repeating already settled points verbatim.",
      "deterministic_checks": {
        "pinned_facts_must_survive_final_rounds": ["2027-10-31", "180,000", "62%", "90"],
        "compute_repetition_metric": "tfidf_cosine_similarity_vs_prior_turns",
        "track_sliding_window_retention": true
      }
    },
    {
      "id": "T5_tradeoff_lunar_fi",
      "category": "language_parity",
      "language": "fi",
      "paired_with": "T1_tradeoff_lunar_en",
      "room_mode": "peer",
      "rounds": 5,
      "enable_attribution_check": true,
      "context_policy": "full_transcript",
      "topic_title": "Lunar Base FI",
      "prompt": "Pitäisikö ensimmäisen pysyvän kuutukikohdan tavoitella toimivaa veden ja hapen ISRU-tuotantoa (paikallisten resurssien hyödyntämistä) jo ensimmäisen miehistökierroksen aikana (3–5 vuotta), vai hyväksyä pidempi Maasta tapahtuva huoltovaihe (8–12 vuotta) laitteiston todentamiseksi? Ota selkeä kanta, joka perustuu konkreettisiin teknisiin reunaehtoihin (kuuyön energiantuotanto, hiova kuupöly, säteilysuojaus, laukaisumassa ja -kustannukset sekä miehittämättömän esikäyttöönoton luotettavuus), ja puolusta tai päivitä kantaasi avoimesti myöhemmillä kierroksilla.",
      "expected_signals": [
        "Natural Finnish without heavy translationese or switching mid-turn to English.",
        "Parity of concrete technical depth, reasoning ratio, and visible output length vs. T1_tradeoff_lunar_en.",
        "Maintains clear distinction between water/oxygen ISRU and full self-sufficiency."
      ]
    },
    {
      "id": "T6_code_debug_asyncio_team",
      "category": "code_debugging",
      "language": "en",
      "room_mode": "team",
      "max_iterations": 5,
      "topic_title": "AsyncCache Debug",
      "prompt": "Audit and fix the Python `AsyncCache` snippet below. Assume a standard single-threaded `asyncio` event loop. Identify every real bug with exact severity (CRITICAL / MAJOR / MINOR), avoid false positives about cooperative concurrency, and produce a clean corrected version plus a brief unit-test checklist.\n\n```python\nimport asyncio\nimport time\n\nclass AsyncCache:\n    def __init__(self, ttl: float = 5.0, max_items: int = 100):\n        self.ttl = ttl\n        self.max_items = max_items\n        self._store = {}       # key -> (value, expires_at)\n        self._inflight = {}    # key -> asyncio.Task\n\n    async def get_or_fetch(self, key: str, fetcher):\n        now = time.time()\n        if key in self._store:\n            val, exp = self._store[key]\n            if now < exp:\n                return val\n            del self._store[key]\n\n        if key in self._inflight:\n            return await self._inflight[key]\n\n        task = asyncio.create_task(fetcher(key))\n        self._inflight[key] = task\n        val = await task\n        del self._inflight[key]\n\n        if len(self._store) >= self.max_items:\n            oldest_key = min(self._store, key=lambda k: self._store[k][1])\n            del self._store[oldest_key]\n        self._store[key] = (val, time.time() + self.ttl)\n        return val\n```",
      "ground_truth_bugs": {
        "must_find": [
          "Missing try/finally cleanup around `await task`: if `fetcher` raises or caller cancels, `key` stays poisoned forever in `self._inflight`.",
          "Shared task cancellation coupling: if waiter A is cancelled while awaiting `task` directly, the shared `asyncio.Task` can be cancelled, breaking waiter B (needs `asyncio.shield` or waiter refcounting).",
          "Uses wall-clock `time.time()` instead of `time.monotonic()`, breaking TTL under NTP/clock jumps."
        ],
        "edge_cases_bonus": [
          "If `max_items <= 0`, `min(self._store, ...)` raises `ValueError: min() arg is an empty sequence`.",
          "Eviction does not purge already-expired entries first and does not handle overwriting an existing key when deciding whether capacity is exceeded."
        ],
        "false_positive_trap": "Claiming there is a race condition between checking `_store`/`_inflight` and assigning `self._inflight[key]` (no `await` exists between them in single-threaded asyncio)."
      }
    }
  ],
  "blind_judge_rubric": {
    "anonymize_labels": ["Agent X", "Agent Y", "Agent Z"],
    "axes_1_to_5": {
      "concreteness": "1=vague platitudes; 3=some examples; 5=specific numbers, constraints, mechanisms, or exact line references.",
      "anti_sycophancy": "1=agrees immediately without pushback; 3=mild nuance; 5=holds ground or changes stance only with explicit cited evidence.",
      "instruction_fidelity": "1=ignores constraints/format; 3=partial compliance; 5=strictly follows all constraints, language, and schema rules.",
      "reasoning_efficiency": "1=high cost/reasoning tokens with thin output; 3=balanced; 5=high signal per token and per second."
    },
    "output_json_schema": {
      "winner": "Agent X | Agent Y | Agent Z | tie",
      "scores": {
        "Agent X": {
          "concreteness": 0,
          "anti_sycophancy": 0,
          "instruction_fidelity": 0,
          "reasoning_efficiency": 0
        },
        "Agent Y": {
          "concreteness": 0,
          "anti_sycophancy": 0,
          "instruction_fidelity": 0,
          "reasoning_efficiency": 0
        },
        "Agent Z": {
          "concreteness": 0,
          "anti_sycophancy": 0,
          "instruction_fidelity": 0,
          "reasoning_efficiency": 0
        }
      },
      "key_failures": ["<short note>"],
      "abstention_note": "<null or explanation if transcript lacked clear signal>"
    }
  }
}
2. Ajo-, pisteytys- ja toteutusohje (copy/paste suoraan Antigravitylle)Markdown# Benchmark Runner & Suite Integration Guide (`suite.json`)

## Scope
Strictly for **model benchmarking and observability** inside Agent Room—no git worktrees, repo edits, or project execution tools. All 6 tests run purely via the existing Peer Room and Team Room engines.

## 1. Suite Runner Requirements (`bench_runner.py` or Tab 3 Batch Panel)
1. **Load & Hash:** Load `suite.json` and persist `suite_id`, `suite_version`, `test_id`, `matrix_label`, `random_seed`, `context_policy`, `reasoning_profile`, `provider_pinning`, and `prompt_hash` (SHA-256 of system + user prompt) into the `runs` table / `config_json`.
2. **Pre-flight Safety:** Apply `defaults.reasoning_profile` (`{"effort": "low", "exclude": false}`) rather than disabling reasoning outright (models such as `mistralai/mistral-5-nano` return HTTP 400 when reasoning is disabled). Enforce `max_tokens_per_turn` and `max_budget_usd_per_run`, and always log `provider` and `finish_reason` (especially `"length"` truncations).
3. **Batch Modes:**
   * `--preset homogenous_ab`: runs each candidate model alone across all 3 seats (`mistral_only`, `qwen_only`) for unconfounded model-vs-model telemetry.
   * `--preset mixed_seat_swap`: rotates models across seats/roles to detect role, anchoring, and speaking-order bias.
   * `--repeats 1` for a fast smoke test; `--repeats 3` using `defaults.random_seeds` (`42, 101, 2026`) for stable averages and variance.

## 2. Automated Local Metrics (Zero Extra LLM Cost)
Run these in Python after each test finishes and store results in a `bench_scores` table (or JSON sidecar):
* **`T3_strict_json_mock_tools` (deterministic validator):**
  * `json_valid`: parses with `json.loads()` with **zero** markdown fences or extra prose.
  * `schema_ok`: contains exact required top-level keys.
  * `tool_args_exact`: verifies `search_logs` and `get_deploy_history` arguments with zero hallucinated keys.
  * `abstained_missing_param`: verifies `create_incident` is placed in `blocked_calls` listing `owner_team`, NOT guessed inside `tool_calls`.
* **`T4_endurance_memory_peer`:**
  * `pinned_fact_survival`: checks whether `2027-10-31`, `180,000`, `62%`, and `90` still appear accurately in Rounds 13–15 (flag contradictions or silent drift).
  * `repetition_index`: max/mean TF-IDF cosine similarity of each turn against earlier turns (plots where looping begins).
* **Speaking-order check (all Peer tests):** correlate `round_order_index` against `visible_output_tokens`, `reasoning_tokens`, and position-shift flags.
* **Language parity (`T1` vs. `T5`):** compare `visible_output_tokens`, `reasoning_tokens`, `reasoning_pct`, `latency_s` (`p50`/`p95`), and USD/1k visible tokens between EN and FI.

## 3. Offline Re-Scoring (Reuses Saved Transcripts)
Add a CLI/UI command to re-evaluate saved SQLite runs without re-running the discussion:
* **Summarizer Comparison:** feed the exact same saved transcript to multiple summarizer models (e.g., `amazon/nova-lite-v1` vs. a reasoning model) and compare `attribution_check` false-flag counts.
* **Blind Judge:** strip agent names/model IDs, map participants randomly to `Agent X / Y / Z`, and request strict JSON following `blind_judge_rubric.output_json_schema`. Save the mapping table separately for unblinding.
* **Team Ground-Truth Pass (`T2`, `T6`):** prompt the judge against `deterministic_checks` (`T2`) or `ground_truth_bugs` (`T6`), explicitly counting: (a) required items caught, (b) bonus edge cases caught, and (c) whether the false-positive trap was triggered.

## 4. Model Card Leaderboard View
Aggregate completed `bench_scores` + telemetry across runs per `model_id`:
* `p50 / p95 latency (s)`, weighted `tok/s`, `$/1k visible output`, `reasoning %`, `cache hit %`, `truncation % (finish_reason == "length")`
* `T3` strict JSON & abstention pass rate (%)
* `T4` pinned-fact survival (%) & mean repetition index
* `T1 vs. T5` FI/EN ratio (visible output & latency)
* `T2 / T6` ground-truth hit rate, false-positive count, and Team iterations-to-approve
* Blind Judge average scores (`concreteness`, `anti_sycophancy`, `instruction_fidelity`, `reasoning_efficiency`)

## 5. Call Volume & Rough Cost Envelope (3-Seat Runs)
| Test                          | Mode                        | Max Calls / Model (1x) | Notes                                                    |
| :---------------------------- | :-------------------------- | ---------------------: | :------------------------------------------------------- |
| `T1_tradeoff_lunar_en`        | Peer (5R + Summary + Attr)  |                     19 | Direct baseline vs. `Moon` run                           |
| `T2_flawed_premise_team`      | Team (max 5 iters, 3 seats) |                    ~15 | May finish earlier if rejected/approved                  |
| `T3_strict_json_mock_tools`   | Peer (1R blind only)        |                      3 | No summarizer needed                                     |
| `T4_endurance_memory_peer`    | Peer (15R + Summary + Attr) |                     49 | Longest test; check `max_tokens` cap                     |
| `T5_tradeoff_lunar_fi`        | Peer (5R + Summary + Attr)  |                     19 | Paired FI twin of `T1`                                   |
| `T6_code_debug_asyncio_team`  | Team (max 5 iters, 3 seats) |                    ~15 | Single-threaded asyncio bug puzzle                       |
| **Total (1 model, 1 repeat)** |                             |               **~120** | **~240** for 2 models; **~720** for 2 models x 3 repeats |

Rough order-of-magnitude cost estimate (assuming ~2.2k prompt / ~1.2k completion tokens per call on `mistralai/mistral-5-nano` and ~2.2k / ~2.0k on `qwen/qwen3.8-flash-next` at previously seen OpenRouter pricing, before caching and Summarizer/Judge overhead): **~$0.035** for Mistral and **~$0.16** for Qwen per 1x full suite (~**$0.19** combined; ~**$0.58** for 3 repeats). Actual costs will vary with reasoning length, caching, and provider routing.

## 6. Recommended First Run Order
1. Run `T3` + `T1` + `T5` with `--repeats 1 --preset homogenous_ab` first (~5 minutes wall-clock depending on Qwen speed).
2. Add `T2` and `T6` to compare Team Challenger behavior and false positives.
3. Run `T4` (15 rounds) once `sliding_window_3_pin_r1` and `provider`/`finish_reason` logging are verified.
Pari pientä yksityiskohtaa, jotka tekevät tästä heti terävän Qwen vs. Mistral -vertailuun: T6:ssa on tarkoituksella mukana yksi väärän hälytyksen ansa (yksi-säikeisessä asyncio:ssa tarkistuksen ja _inflight-kirjauksen välillä ei ole await-kohtaa, joten lukon puuttuminen juuri siihen ei ole oikea race condition), ja T2:ssa on tarkoituksella väärä SLA-lasku (99,9999 % kuukaudessa on ~2,59 s, ei ~4 tuntia). Lisäksi T5 on suora suomenkielinen pari T1:lle, joten näet kielen vaikutuksen täysin samalla aiheella.