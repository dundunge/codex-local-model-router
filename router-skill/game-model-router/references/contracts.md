# Router Contracts

## Task

Required fields: `task_id`, `task_type`, `title`, `objective`, `scope`, `constraints`, `acceptance_criteria`, `source_refs`, `risk`, `mode`, `version_impacts`, and `status`.

- `status` must be `frozen` before packing.
- `source_refs` identify user decisions, design documents, code, tests, or external evidence.
- `version_impacts` may contain `design`, `code`, `content`, and `asset`.
- Changing scope or acceptance criteria after packing requires a new packet; a material change should use a new task.

## Packet

Packets include the full task, selected route, project versions, source sections, omitted optional paths, and `packet_sha256`. A selected route may include one fixed `executor`; it is part of the packet hash. Required files are never truncated. Responses must echo the packet hash and versions.

## Result

Results contain `status`, summary, produced artifacts, issues, assumptions, and source references. Every artifact records a project-relative path and SHA-256. `completed` means the worker finished; it does not mean accepted.

Stateless Grok, DeepSeek, Reasonix, and Antigravity CLI invocations cannot write trusted project artifacts and therefore return `artifacts: []`. Treat these results as candidate evidence for a later formal implementation/integration task. Do not weaken `accept` to accept an artifact-free external candidate.

## Run

Each live executor attempt writes an append-only diagnostic record beneath `.game-router/runs/`. Record the task and packet identity, executor, frozen route identity, redacted command/transport metadata, timestamps, duration, exit state, stdout/stderr hashes, validation errors, and final result path.

Never record the prompt, raw stdout, Authorization header, API key, provider credential, or arbitrary environment values. A run record proves how a call was attempted; it does not make an invalid Result trustworthy.

## Review

Raw reviews contain reviewer identity, covered dimensions, verdict, artifact hash, and issues. Issues include severity, blocking, evidence, and suggested fix. `review-merge` adds blocking issues for absent configured dimensions.

## Checkpoint

An accepted checkpoint records task, packet, result, merged review, and artifact hashes plus versions before and after acceptance. Checkpoints are append-only. If a checkpoint already exists with different evidence, stop and create a new task or explicit change workflow.
