# Security

This project intentionally separates the Codex control layer from external model workers.

- Never commit API keys, provider login data, `.env` files, packets, raw model output, or run records.
- Review every packet before authorizing an external call. A packet may contain project source text.
- External model output is candidate evidence, not trusted project state.
- Report a vulnerability privately through GitHub's security advisory feature for this repository.

Do not include real credentials, proprietary source code, or raw provider responses in a report.
