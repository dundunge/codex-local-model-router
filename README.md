# Codex Local Model Router

[English](README.md) | [简体中文](README.zh-CN.md)

Use Codex as the familiar main interface while explicit Luna-low Bridge Agents call locally configured Grok, DeepSeek, Gemini, and Opus workers through an auditable project Router.

```text
Current Codex parent model (chair, implementation, decisions)
        ↓ frozen task + minimum packet
gpt-5.6-luna / low Bridge Agent (transport only)
        ↓ one fixed Router executor
Grok CLI / DeepSeek API / Antigravity Gemini / Antigravity Opus
        ↓ structured candidate
Router hash + identity + version validation
        ↓
Parent Codex review, integration, tests, and optional acceptance
```

The external model is never registered in Codex's native model picker. The parent Codex model stays in control. A Bridge does not solve the task, edit formal files, select a different model, chair a roundtable, or accept a result.

## Included components

| Component | Explicit entry | Purpose |
|---|---|---|
| Audited Router Skill | `$game-model-router` | Freeze tasks, pack minimum context, invoke fixed transports, validate, review, accept, and recover |
| Grok plugin | `$ask-grok` | One configured Grok candidate |
| DeepSeek plugin | `$ask-deepseek` | One configured DeepSeek candidate |
| Gemini plugin | `$ask-gemini` | One configured Antigravity Gemini candidate |
| Opus plugin | `$ask-opus` | One configured Antigravity Opus candidate |
| Roundtable plugin | `$model-roundtable` | Parallel independent candidates, synthesized by the current parent Codex model |
| Four Bridge Agents | `game_*` | Luna-low packet-bound transport sessions |

## Requirements

- Codex with Custom Agents and Multi-agent enabled.
- Python 3.10 or newer. The Router uses the standard library only.
- Enough child-agent capacity for the requested calls. A four-member roundtable needs four child slots in addition to the parent.
- At least one configured executor:
  - Grok CLI (`grok`) with its own login state.
  - DeepSeek API through `DEEPSEEK_API_KEY` or an env file explicitly named by `GAME_ROUTER_DEEPSEEK_ENV_FILE`.
  - Antigravity CLI (`agy`) with the desired Gemini and/or Opus models.
  - Reasonix is also supported by the Router as an optional fallback transport.

This repository does not bundle, install, endorse, or authenticate any third-party CLI or model service.

## Install

Clone the repository, then install the Router Skill and Bridge Agents into your Codex home:

```powershell
git clone https://github.com/dundunge/codex-local-model-router.git
cd codex-local-model-router
python scripts/manage.py install --json
python scripts/manage.py verify --json
```

`CODEX_HOME` is respected. When unset, the installer uses `~/.codex`. Existing managed paths are never overwritten unless you explicitly pass `--force`.

Add the repository as a Git-backed plugin marketplace:

```powershell
codex plugin marketplace add dundunge/codex-local-model-router@v0.1.0
```

Then open `/plugins` in Codex and install whichever entries you want: `local-grok`, `local-deepseek`, `local-gemini`, `local-opus`, and/or `model-roundtable`. Start a new Codex task after installing or upgrading so the new Skills and Custom Agents are loaded. Use `@main` instead of a release tag only when you intentionally want the latest unreleased changes.

For development from a local checkout:

```powershell
codex plugin marketplace add .
```

Official OpenAI documentation describes repository marketplaces at `.agents/plugins/marketplace.json` and supports GitHub shorthand, Git URLs, or local marketplace roots.

## Configure a project

The global runtime constrains transports. Every project's model names, reasoning effort, routes, tasks, packets, results, reviews, and checkpoints remain under that project's `.game-router/` directory.

Initialize a project:

```powershell
$Router = Join-Path $env:CODEX_HOME 'skills/game-model-router/scripts/game_model_router.py'
python $Router init --project . --title 'My Project' --json
python $Router doctor --project . --probe-executors --json
```

Add profiles using model IDs that your provider actually exposes. A full example is in [examples/minimal-project/README.md](examples/minimal-project/README.md). Model releases are configuration, not plugin code: update a profile when Grok, DeepSeek, Gemini, or Opus changes.

## Use

Single model:

```text
Use $ask-grok to challenge this implementation plan.
Use $ask-deepseek to inspect this algorithm for correctness risks.
Use $ask-gemini to extract the important facts from these sources.
Use $ask-opus to review this architecture.
```

Roundtable:

```text
Use $model-roundtable to compare this with my configured Grok, Opus, Gemini, and DeepSeek profiles.
```

The parent Codex model creates one shared frozen task, one immutable packet per participant, and spawns Bridge Agents without inherited conversation history (called `fork_turns="none"` by the current collaboration API). It validates every result separately, preserves disagreements and minority views, and makes the final recommendation. It never uses majority vote as an acceptance rule.

## Trust, privacy, and cost boundaries

- A packet may contain source code or other project text. Inspect it before an external call.
- Do not route confidential data unless your organization permits that provider and transfer.
- The Router rejects common secret and credential paths and records source hashes, but you remain responsible for the packet's contents.
- Credentials stay in provider login state or environment variables. They must never enter packets, prompts, results, run records, or Git.
- External output is candidate evidence with no trusted project artifact. `completed` does not mean `accepted`.
- Generation, review, integration, and acceptance are separate steps.
- Calls may incur provider charges. Use Router dry-run and mock flows before live calls.
- `.game-router/packets`, `results`, `runs`, and `tmp` should normally remain out of Git.

## Validate and test

```powershell
python -m unittest discover -s tests -v
python router-skill/game-model-router/scripts/test_game_model_router.py
python scripts/manage.py verify --json
```

`doctor --probe-executors` performs non-paid readiness probes where supported. It does not prove that your account is authorized for every model.

## Upgrade and uninstall

Upgrade the Git marketplace with Codex, check out the desired release, then reinstall the runtime files:

```powershell
codex plugin marketplace upgrade codex-local-model-router
python scripts/manage.py install --force --json
python scripts/manage.py verify --json
```

Uninstall only files that still match the installation receipt:

```powershell
python scripts/manage.py uninstall --json
```

Modified files are preserved and reported. Uninstall never removes project `.game-router` data, credentials, provider login state, or third-party CLIs.

## Design rules

- Project files and accepted checkpoints are authority; model responses are provisional.
- Route per task, not per whole Codex conversation.
- Profiles own external model IDs and effort; Bridge templates own only transport behavior.
- Required context is never silently truncated.
- Packet hash, versions, provider, model, profile, and executor must match.
- Bridge Agents never spawn Bridge Agents.
- The current parent Codex model chairs roundtables; there is no fifth Luna chair.
- Failed participants are retried independently without repeating successful calls.

See the Router references for [architecture](router-skill/game-model-router/references/architecture.md), [contracts](router-skill/game-model-router/references/contracts.md), and [executors](router-skill/game-model-router/references/executors.md).

## Contributing

Keep the Router deterministic, provider credentials external, and plugin Skills narrow. Add tests for every contract or security-boundary change. Never commit real packets, provider output, run records, or credentials.

## License and trademarks

MIT. Grok, DeepSeek, Gemini, Claude, Opus, Antigravity, OpenAI, ChatGPT, and Codex are trademarks or product names of their respective owners. This community project is not affiliated with or endorsed by those providers.
