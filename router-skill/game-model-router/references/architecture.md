# Routing Architecture

## Principles

- Route per task, not per project session.
- Treat task contracts and project files as authority; treat model output as provisional.
- Carry project version numbers and packet hashes through every response.
- Separate generation from review and acceptance.
- Fail closed on missing required context, stale responses, missing review coverage, or changed artifacts.
- Keep providers configurable, executors constrained, and credentials external.

## Configuration boundary

The base ships with empty `profiles` and `routes`. The game project owner defines:

- profile name, provider, model, reasoning effort, optional fixed executor, and optional cost tier;
- task-type routes and their normal, economy, quality, and critical profiles;
- mandatory review dimensions.

The router does not recommend or infer assignments. Once configured, `critical` risk selects `critical_profile`; economy and quality modes select their corresponding profiles. These choices affect only the packet and worker invocation plan, never the interactive model, user-level `.codex/config.toml`, or codex2api routing.

Keep provider and executor distinct. Provider/model fields describe who the Result claims performed the task. The executor is the transport used to reach that worker. Bind only a built-in executor; never store a shell command.

## Codex Multi-agent bridge

```text
Codex desktop / CLI main agent
├─ native conversation path ── Codex provider or codex2api
└─ custom subagent workflow
   ├─ game_grok ─────── game-model-router ── Grok CLI
   ├─ game_deepseek ─── game-model-router ── DeepSeek OpenAI-compatible API
   ├─ game_antigravity_gemini ─ game-model-router ── agy / packet-bound Gemini
   └─ game_antigravity_opus ─── game-model-router ── agy / packet-bound Claude
```

Custom agents are thin Codex sessions loaded from `~/.codex/agents/`; they are not third-party models registered in the native model picker. Their activity is visible in Codex, while the external CLI/API produces the packet-bound candidate result. The global agents and Router code are shared, but every task contract, profile, packet, result, run record, review, and checkpoint stays beneath the selected project's `.game-router/` directory.

## Lifecycle

```text
task-new → route → pack → invoke/external worker → validate-response
         → formal integration when needed → independent reviews
         → review-merge → accept → status
```

`invoke` remains dry-run for profiles without an executor and supports mock validation explicitly. Grok, Reasonix, and Antigravity CLI run in an empty temporary directory with only the generated prompt and schema. DeepSeek receives the same prompt through an OpenAI-compatible HTTPS request. Load credentials from provider-managed configuration or environment variables and retain only a redacted run record.

Live external calls are stateless candidate-generation steps. They return no trusted artifacts. Integrate useful candidates through a formal Codex implementation task before review and acceptance. Use only the supported `agy` print interface for Antigravity; never substitute the desktop executable or internal language server.

## Version domains

- `design_version`: rules, economy, progression, UX intent, architecture decisions.
- `code_version`: runtime, tools, tests, build scripts.
- `content_version`: levels, quests, dialogue, balance tables, localization.
- `asset_version`: art, audio, animation, import settings, asset metadata.

Only `accept` advances declared domains. A response produced against older versions is stale.
