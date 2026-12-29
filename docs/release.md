# Release

The client is prepared for a public beta once the critical review gate and
pre-go-live configuration are complete.

## Public Beta Expectations

- README, docs, examples, and onboarding files are public-safe.
- CI runs Ruff format, Ruff lint, mypy, Pyright, pytest, coverage, build, and
  Twine metadata checks.
- Coverage remains above the configured gate.
- Examples compile and use environment-based clients.
- The source distribution includes docs, examples, OpenAPI, tests, and public
  governance files.
- The wheel contains importable package code only.

## Publishing

PyPI publishing uses Trusted Publishing through GitHub Actions OIDC only, as
SECURITY.md and CONTRIBUTING.md require. Do not add long-lived PyPI tokens to
repository secrets, including as a fallback.

### GitHub release

Every publish dispatch needs a `## <version>` section in `CHANGELOG.md`. The
preflight job runs `scripts/changelog_section.py <tag>`, which prints that
section and fails when it is missing or empty, so a gap stops the run before
the PyPI upload. After a successful upload the `github-release` job (the only
job with `contents: write`) creates the GitHub release for the tag with that
section as notes, marked `--latest`; relative links in the notes point at the
tag on GitHub. Re-running the workflow when the release already exists leaves
it unchanged.

Before public go-live, confirm branch protection, required checks, CODEOWNERS,
secret scanning, push protection, and protected publishing environments.
