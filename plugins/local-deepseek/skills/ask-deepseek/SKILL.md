---
name: ask-deepseek
description: "Explicitly send one frozen, auditable project task to the user's DeepSeek OpenAI-compatible API through the existing Codex Multi-agent V2 bridge and game-model-router. Use only when the user invokes $ask-deepseek or explicitly asks to open a DeepSeek model subagent for a task or an existing DeepSeek packet."
---

# Ask DeepSeek

Use `$game-model-router` as the routing authority. Keep the parent Codex model unchanged. Treat this explicit invocation as authorization for one DeepSeek call only.

## Prepare the packet

1. Resolve the active project root and require `<project>/.game-router/router.json` and `state.json`. If either is absent, stop and tell the user to initialize/configure the Router; never initialize it silently.
2. If the user supplies a packet, require it beneath that project's `.game-router/packets/`. Read it and verify its project identity/hash through the Router or its normal validation path. Require route executor `deepseek` and a DeepSeek provider/model profile.
3. If no packet is supplied, inspect `.game-router/router.json` and choose one existing profile whose executor is `deepseek` (including provider-inferred `deepseek-api`). If zero profiles match, stop with a configuration error. If multiple match and the user's requested model does not select exactly one, ask the user which profile to use.
4. Freeze a minimal task contract from the user's request with the Router, then pack only necessary project sources using the selected profile. Never rewrite the profile's model or reasoning effort.

## Delegate

Spawn exactly one `game_deepseek` custom subagent without inherited parent turns (`fork_turns="none"` in the current collaboration API). Give it only the absolute project root, frozen packet path, an explicit result path inside `.game-router/results/`, and a reasonable timeout. Do not call the API directly, do not use Reasonix or another provider, and do not let the bridge spawn further agents.

Wait for the bridge to finish. Return the validated `provider`, `model`, `profile`, `executor`, result path, run-record path, `status`, `summary`, `issues`, `assumptions`, and safe usage metadata when available. On failure, preserve the Router's diagnostic instead of claiming DeepSeek completed.

## Boundaries

- Treat the external result as candidate evidence, not accepted project truth.
- Do not run `accept`, create a checkpoint, modify formal project files, or integrate the candidate unless the user separately asks Codex to do so.
- Do not expose credentials, raw prompts, raw provider output, or arbitrary environment values.
