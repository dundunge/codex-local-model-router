---
name: game-model-router
description: "Initialize and operate an auditable Codex multi-agent model router for software, game, research, content, and review tasks. Use when Codex needs to freeze and route packet-bound candidate work to Grok CLI, DeepSeek API, Reasonix, Antigravity, or Codex custom agents; validate worker identity, results, versions, and hashes; merge reviews; create accepted checkpoints; recover state; or diagnose local executor readiness without changing the interactive Codex model path."
---

# Codex Local Model Router

Treat project files and accepted checkpoints as authority. Treat every model as a replaceable worker. Keep task contracts, packets, results, reviews, and acceptance project-local; never change the parent Codex session model or user-level `config.toml`.

## Initialize and diagnose

Resolve `<skill-dir>`, then run:

```powershell
python "<skill-dir>\scripts\game_model_router.py" init --project "<game-project>" --title "<game-name>" --json
python "<skill-dir>\scripts\game_model_router.py" doctor --project "<game-project>" --probe-executors --json
```

Use the probe only for non-paid readiness checks. Treat `installed-unverified` and missing credentials as real states; never claim an executor is ready from executable presence alone.

## Configure profiles and routes

Bind only a fixed executor. Never store an arbitrary shell command.

```powershell
python "<skill-dir>\scripts\game_model_router.py" profile-set --project "<game-project>" --name "grok-worker" --provider "grok-cli" --model "grok-4.5" --reasoning-effort high --executor grok --json
python "<skill-dir>\scripts\game_model_router.py" profile-set --project "<game-project>" --name "deepseek-worker" --provider "deepseek-api" --model "deepseek-v4-flash" --reasoning-effort high --executor deepseek --json
python "<skill-dir>\scripts\game_model_router.py" profile-set --project "<game-project>" --name "antigravity-gemini" --provider "antigravity-cli" --model "gemini-3.6-flash-high" --reasoning-effort high --executor antigravity --json
python "<skill-dir>\scripts\game_model_router.py" profile-set --project "<game-project>" --name "antigravity-opus" --provider "antigravity-cli" --model "claude-opus-4-6-thinking" --reasoning-effort high --executor antigravity --json
python "<skill-dir>\scripts\game_model_router.py" route-set --project "<game-project>" --task-type "<task-type>" --default-profile "<profile>" --review-dimension "<dimension>" --json
```

Supported executors are `grok`, `deepseek`, `reasonix`, and `antigravity`. Leave `executor` absent for Codex, codex2api, image generation, or another externally managed path; `invoke` then remains a dry run.

Keep model names and reasoning effort in each project's profiles. The global Router and Bridge Agents constrain transports, not model generations. Add or switch project profiles when newer models become available; do not hard-code release-specific models into the transport layer.

## Freeze and pack a task

1. Define objective, scope, constraints, acceptance criteria, sources, risk, and version impacts.
2. Freeze the contract before delegation. Create a new packet whenever material scope or acceptance criteria change.
3. Include every required input in full. Drop optional inputs before truncating required context.
4. Create separate packet files when comparing profiles in parallel.

```powershell
python "<skill-dir>\scripts\game_model_router.py" task-new --project "<game-project>" --task-type "<task-type>" --title "<title>" --objective "<objective>" --accept "<criterion>" --source-ref "<source>" --version-impact code --json
python "<skill-dir>\scripts\game_model_router.py" pack --project "<game-project>" --task ".game-router/tasks/<task-id>.json" --required "<required-file>" --include "<optional-pattern>" --profile "<profile>" --output ".game-router/packets/<task-id>.<profile>.packet.json" --json
```

Read `references/contracts.md` before changing task, packet, result, run, review, or checkpoint fields. Read `references/architecture.md` before changing routing policy, provider/executor boundaries, escalation, or acceptance behavior.

## Delegate with Codex Multi-agent

Use the custom agents installed under `$CODEX_HOME/agents/` as thin bridges available to local Codex projects. Spawn them without inherited parent turns (`fork_turns="none"` in the current collaboration API) so each bridge receives only the project root, frozen packet path, result path, and timeout:

- `game_grok` invokes the packet through Grok CLI.
- `game_deepseek` invokes the packet through DeepSeek's OpenAI-compatible API.
- `game_antigravity_gemini` invokes a packet-bound Gemini model through `agy`.
- `game_antigravity_opus` invokes a packet-bound Claude model through `agy`.

Four personal plugins provide explicit UI entry points without replacing this Multi-agent V2 layer:

- `local-grok` / `$ask-grok` spawns only `game_grok`.
- `local-deepseek` / `$ask-deepseek` spawns only `game_deepseek`.
- `local-gemini` / `$ask-gemini` spawns only `game_antigravity_gemini`.
- `local-opus` / `$ask-opus` spawns only `game_antigravity_opus`.

The `model-roundtable` plugin adds an explicit `$model-roundtable` orchestration entry. The current parent Codex model chairs the meeting; it creates one common frozen task, one unique packet per selected profile, and directly spawns the matching Bridge Agents in parallel. It must not call the four single-model plugin Skills, create a Luna chair Agent, reuse default packet/result paths, or accept external candidates. The default stable profiles are `grok-worker`, `antigravity-opus`, `gemini-analyst`, and `deepseek-worker`; each meeting resolves and freezes their current model identities from project configuration so future upgrades do not require plugin code changes.

These plugin skills disable implicit invocation. Selecting or explicitly invoking one authorizes one matching external candidate call; it does not switch the parent Codex model, authorize another provider, accept a result, or modify formal project files. Each plugin must use an existing matching project profile and packet route so future model upgrades remain project configuration rather than plugin code changes.

When the user requests multi-model comparison or two independent packet-bound jobs can run concurrently, explicitly delegate one packet to each matching Bridge Agent, wait for all requested agents, then consolidate their validated results. Do not delegate the same packet to duplicate workers unless independent sampling is intentional and recorded. Do not let a Bridge Agent spawn another Bridge Agent.

For a single worker, invoke directly:

```powershell
python "<skill-dir>\scripts\game_model_router.py" invoke --project "<game-project>" --packet "<packet.json>" --executor grok --timeout-sec 600 --live --json
python "<skill-dir>\scripts\game_model_router.py" invoke --project "<game-project>" --packet "<packet.json>" --executor deepseek --timeout-sec 600 --live --json
python "<skill-dir>\scripts\game_model_router.py" invoke --project "<game-project>" --packet "<antigravity-packet.json>" --executor antigravity --timeout-sec 600 --live --json
```

Let the packet's configured executor win. Reject an explicit executor that conflicts with it. Omitting `--live` remains a dry-run even when a packet binds an executor; use `--mock` for zero-cost contract tests. Keep credentials in provider-managed login state or explicitly configured environment files. DeepSeek resolves `DEEPSEEK_API_KEY` without logging it. Never place credentials in packets, prompts, results, run records, or arguments.

Live external executors run statelessly and return candidate evidence with `artifacts: []`. Do not accept such a candidate directly as a formal project checkpoint. Integrate the candidate through a formal Codex implementation task, produce and hash the actual artifact, then review and accept that artifact.

Read `references/executors.md` when diagnosing CLI discovery, API environment variables, output envelopes, isolation, or Antigravity support.

## Validate, review, and accept

`invoke` validates identity fields, versions, packet hash, and result structure before writing a live result. Re-run explicit validation when importing an external result:

```powershell
python "<skill-dir>\scripts\game_model_router.py" validate-response --project "<game-project>" --packet "<packet.json>" --input "<result.json>" --json
python "<skill-dir>\scripts\game_model_router.py" review-merge --project "<game-project>" --task "<task.json>" --artifact "<artifact>" --input "<review.json>" --json
python "<skill-dir>\scripts\game_model_router.py" accept --project "<game-project>" --task "<task.json>" --packet "<packet.json>" --result "<trusted-result.json>" --review "<merged-review.json>" --json
```

Block acceptance on stale versions, changed hashes, absent review dimensions, critical issues, or an artifact not covered by the merged review. Advance only declared version domains. Never let routing or acceptance commit Git, publish a build, overwrite unrelated files, or alter codex2api configuration.

## Recover

Use `status` to find the next trustworthy step. Preserve accepted checkpoints as append-only evidence. Keep codex2api and native Codex profiles available alongside local executors; this router chooses per task, not for the whole desktop conversation.
