---
name: model-roundtable
description: "Explicitly convene an auditable multi-model roundtable through Codex Multi-agent bridges and game-model-router. Use only when the user invokes $model-roundtable or explicitly asks for a roundtable, panel, council, or parallel comparison among the configured Grok, Opus, Gemini, and DeepSeek project profiles."
---

# Model Roundtable

Keep the current parent Codex model as chair and final synthesizer. Use `$game-model-router` as the contract and provenance authority. Do not create a roundtable chair subagent and do not invoke `$ask-grok`, `$ask-deepseek`, `$ask-gemini`, or `$ask-opus` from this workflow.

Treat explicit invocation as authorization for one call to each selected participant. The default participants are all four:

| Participant | Required project profile | Frozen model family | Bridge Agent |
|---|---|---|---|
| `grok` | `grok-worker` | configured `grok-` family model | `game_grok` |
| `opus` | `antigravity-opus` | configured `claude-opus-` family model | `game_antigravity_opus` |
| `gemini` | `gemini-analyst` | configured `gemini-` family model | `game_antigravity_gemini` |
| `deepseek` | `deepseek-worker` | configured `deepseek-` family model | `game_deepseek` |

Resolve models from the selected project's profiles and freeze the resolved identities into packets. Do not silently substitute another profile, provider, executor, model family, or reasoning effort. Future model upgrades happen by updating these stable project profiles, not by changing this Skill.

## Parse the meeting request

1. Default to `participants=grok,opus,gemini,deepseek` when the user does not provide a participant list.
2. Accept a unique subset of the four aliases. Require at least two participants; direct a one-participant request to the corresponding single-model plugin.
3. Use independent first-round answers by default. Do not expose one participant's answer to another.
4. Interpret a requested debate or reconsideration as a separate later phase requiring new packets and explicit additional external calls. Never add that phase implicitly.

## Freeze one common task

1. Resolve the active project root and require `.game-router/router.json` and `state.json`. Never initialize or reconfigure the Router silently.
2. Require the global Router Skill and every selected global Bridge Agent to be available. If any dependency is absent, stop before creating a task and identify the missing component.
3. Read the Router configuration and require every selected stable profile to exist and match its expected provider, executor, and model family:
   - `grok-worker`: provider `grok-cli`, executor `grok`, model in the `grok-` family.
   - `antigravity-opus`: provider `antigravity-cli`, executor `antigravity`, model in the `claude-opus-` family.
   - `gemini-analyst`: provider `antigravity-cli`, executor `antigravity`, model in the `gemini-` family.
   - `deepseek-worker`: provider `deepseek-api`, executor `deepseek`, model in the `deepseek-` family.
4. Create exactly one new frozen task contract from the user's question. Use a fresh Router-generated task ID. Give every participant the same objective, scope, constraints, acceptance criteria, source references, risk, mode, version impacts, and required source files.
5. Treat a material change to the question, scope, or acceptance criteria as a new meeting and new task.

## Create immutable participant packets

Pack one packet per selected profile from the same frozen task. Always pass an explicit unique output path:

```text
.game-router/packets/<task-id>.grok-worker.packet.json
.game-router/packets/<task-id>.antigravity-opus.packet.json
.game-router/packets/<task-id>.gemini-analyst.packet.json
.game-router/packets/<task-id>.deepseek-worker.packet.json
```

After packing, record each packet path and `packet_sha256`. Do not repack or overwrite a participant packet during the meeting. If any packet fails validation, stop before spawning any participant.

## Run the first round

Spawn exactly one matching Bridge Agent per participant without inherited parent turns (`fork_turns="none"` in the current collaboration API) and run selected participants concurrently. Give each Bridge only the absolute project root, its own packet path, an explicit unique result path, and a reasonable timeout.

Require Multi-agent to be enabled and enough child-thread capacity for all selected participants before starting external calls. Detect the effective capacity instead of assuming a personal configuration. If the host cannot provide the selected capacity, stop before invocation rather than silently turning a parallel first round into a staggered comparison.

Use result paths that include the task, profile, packet hash prefix, and attempt number:

```text
.game-router/results/<task-id>.<profile>.<packet-sha-prefix>.attempt-1.json
```

Before spawning, deduplicate by `(task_id, profile, packet_sha256)` within this meeting. If the same participant is also requested through a single-model plugin or direct `game_*` instruction in the same user turn, run it only through the roundtable and report that duplicate suppression.

The Bridge mapping is fixed:

- `grok` -> `game_grok`
- `opus` -> `game_antigravity_opus`
- `gemini` -> `game_antigravity_gemini`
- `deepseek` -> `game_deepseek`

Gemini and Opus may run concurrently through separate packets and isolated Router temporary directories. Do not start duplicate calls for the same participant unless independent sampling is explicit and recorded.

Wait for every selected Bridge until its timeout. Do not let any Bridge spawn another agent, change a packet, call a different executor, edit formal project files, or accept a result.

## Validate and recover

Accept only results whose task ID, profile, provider, model, project versions, and packet hash match the frozen packet and whose Router validation succeeded.

- Retry only a failed transport/provider call, at most once, and only when the user has authorized retry or the failure is clearly transient and the original invocation authorization still applies.
- Reuse the same immutable packet for retry and write `attempt-2`; never overwrite attempt 1.
- Do not retry identity, packet hash, schema, profile, project-version, or model-family mismatches. Mark that participant invalid.
- Preserve each successful result and run-record path.

Proceed with a degraded synthesis when at least two participants return valid results. With fewer than two valid results, report the available individual opinion and failures, but do not claim a roundtable consensus.

## Chair the synthesis

The parent Codex model must synthesize only validated participant results. Do not ask a fifth model or Luna chair Agent to summarize them. Return:

1. Meeting identity: task ID, project versions, participants, resolved profiles/models, packet hashes, result paths, and absent/invalid members.
2. Consensus: claims supported independently by at least two valid participants.
3. Disagreements: incompatible conclusions, assumptions, evidence, or priorities, attributed by participant.
4. Unique contributions: useful points raised by only one participant.
5. Risk assessment: unresolved uncertainty, missing evidence, and likely failure modes.
6. Chair's judgment: the parent Codex model's recommended conclusion and why it accepts or rejects particular arguments.
7. Next actions: verification or implementation steps, clearly separated from the external candidates.

## Boundaries

- Treat every external response as candidate evidence, never accepted project truth.
- Do not run `accept`, advance project versions, create a formal checkpoint, modify project artifacts, commit, publish, or alter Codex/codex2api configuration.
- Do not expose credentials, raw prompts, raw provider output, or arbitrary environment values.
- Do not imply unanimity when only a majority agrees, or consensus when fewer than two valid participants returned.
