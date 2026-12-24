# Change tracking

Read [CHANGELOG.md](CHANGELOG.md) before editing and check the current Git diff. Read [README.md](README.md) for the API and local test commands.

For each change, update the log in the same patch. Group related edits under one entry, newest first. Record removals and moves explicitly. Preserve past entries and link follow-up fixes by ID. Do not record secrets or personal data.

```md
## YYYY-MM-DD

### AREA-01 · Added / Changed / Fixed / Removed / Verified · Short title

- **Before → after** — What changed, why, and what users or callers experience.
- **Where** — Relative paths, old → new locations, affected routes or models. Include a commit or PR if known.
- **Checks** — What passed, what failed or was skipped, and any migration or follow-up needed.
```

Choose one change category and a new ID. For cross-repository work use the same RATE ID in both logs and describe each side separately. Keep plans separate from shipped behavior. Git remains the source for exact diffs. No separate commit is needed just to add a hash.
