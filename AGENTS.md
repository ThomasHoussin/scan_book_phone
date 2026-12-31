# Project Agent Guide

## Project Overview

`scan-book` turns a folder of iPhone photos of a book into a clean PDF, on a Mac, with one command. It prepares the photos, then hands them to [Aglaïa](https://github.com/yb85/aglaia), which splits, straightens, dewarps and binarizes the pages.

User documentation: [`README.md`](README.md) in English and [`README.fr.md`](README.fr.md) in French. The user-facing messages of the script are in French; code, comments and agent instructions are in English.

## Tech Stack

- Python 3.12 only (required by Aglaïa), managed with `uv`
- Aglaïa 1.0.2, Apple Vision (through pyobjc), OpenCV
- `sips`, shipped with macOS, for HEIC conversion
- pytest and Ruff

## Project Structure

```text
src/scan_book/cli.py           # The command: list photos, convert, choose DPI, run Aglaïa
src/scan_book/page_crop.py     # Crop a photo to the edges of the page (Apple Vision)
src/scan_book/orientation.py   # Which way up a photo is (Apple Vision)
tests/                         # pytest
docs/git_hooks/                # Commit message hooks, to copy into .git/hooks/
livres/                        # Generated books (git-ignored)
.aglaia/                       # Aglaïa models, config and logs (git-ignored)
```

## Commands

```bash
uv sync                        # Install everything in .venv
uv run scan-book PHOTOS_DIR    # Make a book
uv run pytest                  # Tests
uv run ruff check --fix        # Lint
uv run ruff format             # Format
```

## Architecture Principles

- **Nothing outside the repo**: Aglaïa is a dependency in `.venv`, never a global install. The `AGLAIA_*_DIR` variables set in `configure_aglaia()` keep its models, config and logs in `.aglaia/`; they must be set before anything reads Aglaïa's config.
- **Aglaïa is pinned to an exact version** because we import its internals (`setup_cli`, `pdf_dpi`, `app_data`, `storage`). When bumping it, check each of these imports and make a real book before committing.
- **Aglaïa does the page processing**: do not reimplement a step it already has. This project only covers what it lacks for iPhone photos (HEIC, wrong orientation, cropping to the paper, wrong DPI tag, first-run setup).
- **No text extraction**: the PDF holds images only. The text is extracted by a separate, tested pipeline; a second, poorer text layer would mislead tools that reuse the text found in a PDF.
- **A photo of a single page is cropped to the paper, and Aglaïa's `PageDetector` step is removed**: that step finds a page by its text and cuts the borders, page numbers and illustrations around it. The default profile does not dewarp either, because `PageDewarper` cuts the first letters of the lines near the binding.
- **A page with a dark area stays in colour**: black and white loses white text on black, whatever the thresholds. Aglaïa can only skip a step on a page already in a project, hence the second run in `redo_in_color()`.
- **The processing runs in a subprocess** (`python -m aglaia run`), called with a list of arguments and never through a shell.
- **DPI is the master parameter**: every Aglaïa step measures in millimetres. iPhone photos carry a meaningless 72 dpi tag, so always pass `force:N`.
- **A book is built in a temporary directory, then moved to `livres/`**: a failed run must leave an existing book untouched. Only the PDF is kept: the `.agl` project takes about 2 GB for 160 pages.
- **Profiles are derived, not copied**: a variant of an Aglaïa profile is generated at run time from the bundled YAML.

## Data Safety

- Never modify, move or delete the user's original photos. Every conversion or rotation writes a copy to a temporary directory.
- Never delete or replace a generated book unless the user passed `--force`.
- Never commit photos, scans or generated books: they are private and may be under copyright.
- Everything runs on the Mac. Do not enable a cloud OCR engine (`mistral_cloud`, OpenAI endpoint) without the user's explicit agreement: it uploads the pages and is billed.

## Development Guidelines

### Keep It Simple (KISS)

- Keep design and implementation as simple as the need allows: no abstraction, option or generality for a use that does not exist yet.
- Add a guard (retry, fallback, lock, re-validation, size or time limit) only when it covers a real risk: before writing one, name who or what can produce the state it guards against. If nothing can, do not write it.
- Do not re-check what a library, the type system or an earlier step already guarantees.
- Tests cover behaviour that can happen; a guard that needs an impossible input to be tested is a sign the guard should go.

### Python

- Type hints on every function signature; avoid `Any`.
- One source of truth per constant: declare it once, next to the code that uses it, and import it elsewhere.
- Import heavy or macOS-only modules (Aglaïa internals, Vision) inside the function that needs them.
- A problem the user can fix ends the command with `SystemExit` and a French message that says what to do. Report an error once, where it is handled.
- A page that is lost or doubtful must be visible in the output: never skip a photo silently.

### Code Style and Linting

- Ruff lints and formats; its configuration is in `pyproject.toml`.
- Comments explain why, not what: no comments restating the next line, no banner separators, no review or ticket markers.
- Delete dead code instead of keeping it "for later": a module imported only by its own tests is dead code.

### Testing Requirements

- All new development must include unit tests unless the change is configuration-only or documentation-only.
- Tests must verify functional behavior, not simply that the code runs.
- Cover nominal, edge, and error cases; verify return values and side effects.
- Mock only the boundaries: the `sips` and `aglaia` subprocesses, and downloads. Do not test constant values or third-party libraries.
- Unit tests do not prove image quality. After a change to conversion, orientation, DPI or profiles, make a real book and look at its pages.

### Post-Development Quality Pipeline

Every substantial implementation plan should include a post-development section naming these agents:

- **test-creator**: unit tests for new or modified code
- **code-reviewer**: code quality, bugs, conventions, and missing tests
- **security-vuln-reviewer**: required when the change touches subprocess calls, file deletion, paths built from user input, downloads, or cloud services
- **lint-fixer**: style and formatting

After implementation, run the applicable quality agents or equivalent checks before considering the task complete.

### Commit Message Convention

This project follows [Conventional Commits](https://www.conventionalcommits.org/). Format: `<type>(<scope>): <description>`.

Types: `feat`, `fix`, `feat!`/`BREAKING CHANGE`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`, `chore`, `revert`.

Scopes: `cli`, `orientation`, `aglaia`, `docs`, `agents`.

Git hooks:

- `prepare-commit-msg`: generates a message with the Claude or Codex CLI when none is given.
- `commit-msg`: rejects messages that do not follow the format.
- Setup: `cp docs/git_hooks/* .git/hooks/`

### Documentation

- Update both [`README.md`](README.md) and [`README.fr.md`](README.fr.md) when an option, a default, a limit or a setup step changes. They say the same thing.
- This file states rules and points to code; do not copy lists that can drift. Every path or command cited must exist.
