# Contributing

Thanks for helping improve Cojak.

## Ground Rules

- Keep changes focused and small.
- Do not commit database files, credentials, or generated import artifacts.

## Development Setup

See [README.md](README.md) for environment setup.

## Suggested Workflow

1. Create a branch from `main`.
2. Make your change with tests or verification notes.
3. Run a local sanity check:

```bash
python -m compileall app
```

4. Update docs when behavior changes.
5. Open a pull request with a clear summary and screenshots for UI changes.

## Pull Request Checklist

- [ ] Change is scoped and documented.
- [ ] No secrets, database files, or generated data committed.
- [ ] Unicode/character data rendering remains correct.

## Reporting Bugs

Please include:

- expected behavior
- actual behavior
- reproduction steps
- route/URL used
- relevant logs (redacted)
