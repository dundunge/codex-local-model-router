# Minimal project configuration

Run the Router `init` command in a real project, then add profiles and routes with `profile-set` and `route-set`. The JSON below is an illustrative starting point; update model IDs to names actually reported by your providers.

```powershell
$Router = Join-Path $env:CODEX_HOME 'skills/game-model-router/scripts/game_model_router.py'
python $Router init --project . --title 'My Project' --json

python $Router profile-set --project . --name grok-worker --provider grok-cli --model grok-4.5 --reasoning-effort high --executor grok --json
python $Router profile-set --project . --name deepseek-worker --provider deepseek-api --model deepseek-v4-flash --reasoning-effort high --executor deepseek --json
python $Router profile-set --project . --name gemini-analyst --provider antigravity-cli --model gemini-3.6-flash-high --reasoning-effort high --executor antigravity --json
python $Router profile-set --project . --name antigravity-opus --provider antigravity-cli --model claude-opus-4-6-thinking --reasoning-effort high --executor antigravity --json
```

These model IDs are examples, not compatibility promises. Profiles are the only place that should need updates when providers release new models.
