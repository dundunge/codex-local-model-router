# Executor Reference

## Selection and safety

Keep `provider`, `model`, and `executor` separate:

- `provider` and `model` are frozen provenance fields echoed by the Result contract.
- `executor` selects one built-in transport implementation.
- An explicit `invoke --executor` may fill an unbound route but must not conflict with a packet-bound executor.

Allow only `grok`, `deepseek`, `reasonix`, and `antigravity`. Do not accept a command string, shell fragment, provider key, or credential as executor configuration.

Write temporary prompts beneath `.game-router/tmp/`, run CLI workers in that isolated directory, and delete it after the call. Store only redacted command metadata, hashes, timing, validation errors, and result paths beneath `.game-router/runs/`; do not store prompts or raw stdout.

## Grok CLI

Discover Grok in this order:

1. `GAME_ROUTER_GROK_BIN`
2. `grok`/`grok.exe` on `PATH`
3. `~/.grok/bin/grok.exe`

Invoke with a prompt file, JSON schema, one turn, no subagents, no memory, no web search, and plan permission. Let Grok's own login state provide credentials. Use `doctor --probe-executors` to run the non-paid `grok models` readiness check; treat `not authenticated` as not ready even if the command exits successfully.

Keep the executor model-agnostic. Let each project's packet select the Grok model and reasoning effort so future profiles can change them without a transport rewrite.

## DeepSeek API

Use DeepSeek directly through its OpenAI-compatible chat-completions shape.

- Credential resolution: `DEEPSEEK_API_KEY`, then the file explicitly named by `GAME_ROUTER_DEEPSEEK_ENV_FILE`
- Optional base URL: `GAME_ROUTER_DEEPSEEK_BASE_URL`, then `DEEPSEEK_BASE_URL`, otherwise `https://api.deepseek.com`
- Optional output cap: `GAME_ROUTER_DEEPSEEK_MAX_TOKENS` in `256..65536`, default `8192`

Append `/chat/completions` unless the configured URL already ends with it. Send one user message containing the frozen packet and Result schema, pass the packet's `reasoning_effort`, request `response_format = {"type":"json_object"}`, disable streaming, and validate the returned JSON before writing it.

Map legacy profile aliases only at transport time:

- `deepseek-flash` → `deepseek-v4-flash`
- `deepseek-pro` → `deepseek-v4-pro`

Let each project's packet select the DeepSeek model and reasoning effort. Retain the profile and alias interfaces so future DeepSeek releases can be enabled by configuration.

Read only the exact `DEEPSEEK_API_KEY` assignment from an explicitly configured env file; do not execute the file, expand variables, or import other secrets. Require an explicitly supplied credential for a custom endpoint. Prefer actual API model IDs in new profiles. Never log the Authorization header, key value, or credential file path.

## Reasonix fallback

Discover Reasonix in this order:

1. `GAME_ROUTER_REASONIX_BIN`
2. `reasonix`, `reasonix-cli`, or `reasonix-cli.exe` on `PATH`
3. `%LOCALAPPDATA%/Reasonix/reasonix-cli.exe`

Invoke `reasonix run --print --output-format json --permission-mode plan` in the isolated directory and send the prompt through stdin. Keep this adapter for Reasonix-specific plugins or future non-DeepSeek providers. Prefer the direct `deepseek` executor when Reasonix is only wrapping the same DeepSeek API.

Accept either a direct Result object or a common JSON envelope whose `result`, `response`, `output`, `final`, `content`, `text`, or `message` field contains the Result object. Never synthesize missing identity fields.

## Antigravity

Discover Antigravity CLI in this order:

1. `GAME_ROUTER_ANTIGRAVITY_BIN`
2. `agy`/`agy.exe` on `PATH`
3. `%LOCALAPPDATA%/agy/bin/agy.exe`

Never use the Electron desktop `Antigravity.exe` or internal `language_server.exe` as the CLI executor.

Invoke `agy` in print mode with a fixed model, plan mode, sandbox, disabled slash expansion, JSON output, a temporary JSON Schema file, a temporary log file, and an explicit print timeout. Because `--print` accepts a string value and Windows limits command-line length, write the full packet Prompt to isolated `prompt.md`; pass only a short instruction asking the worker to read that file. Keep the isolated directory free of every other project file.

Use the exact available model IDs returned by `agy models`, including:

- `gemini-3.6-flash-high`
- `claude-opus-4-6-thinking`

Pass `--effort` for Gemini models that support it. Do not pass `--effort` to current `claude-*` models; keep the Router's reasoning field as provenance only because `agy` rejects that flag before invocation.

Treat `agy models` as the non-paid readiness probe. Validate the final JSON through the same Result contract as every other executor.

With `--output-format json` and a schema, expect an envelope containing `conversation_id`, `status`, `response`, `duration_seconds`, `num_turns`, `structured_output`, `json_schema`, and `usage`. Extract the Result from `structured_output`; retain only safe envelope metadata in the run record.

## Bridge Agents

Keep Bridge Agents narrow:

1. Receive only project root, packet path, optional result path, and timeout.
2. Call the matching fixed executor through the Router.
3. Read only the validated result and redacted run record.
4. Return paths and a concise result summary to the parent Agent.
5. Never edit formal project artifacts, accept checkpoints, change model configuration, or spawn another Bridge Agent.
