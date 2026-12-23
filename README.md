# SciTeX Hub (<code>scitex-hub</code>)

<p align="center">
  <a href="https://scitex.ai">
    <img src="static/shared/images/scitex_logos/scitex-icons/scitex-icon-navy-inverted.png" alt="SciTeX" width="80">
  </a>
</p>

<p align="center"><b>A self-hostable browser workspace connecting research projects, apps and collaborators.</b></p>

<p align="center">
  <a href="src/scitex_hub/_skills/scitex-hub/SKILL.md">Full Documentation</a> · <code>uv pip install "scitex-hub[all]"</code>
</p>

<!-- scitex-badges:start -->
<p align="center">
  <a href="https://pypi.org/project/scitex-hub/"><img src="https://img.shields.io/pypi/v/scitex-hub?label=pypi" alt="pypi"></a>
  <a href="https://pypi.org/project/scitex-hub/"><img src="https://img.shields.io/pypi/pyversions/scitex-hub?label=python" alt="python"></a>
  <a href="https://github.com/scitex-ai/scitex-hub/actions/workflows/rtd-sphinx-build-on-ubuntu-latest.yml"><img src="https://img.shields.io/github/actions/workflow/status/scitex-ai/scitex-hub/rtd-sphinx-build-on-ubuntu-latest.yml?branch=develop&label=docs" alt="docs"></a>
</p>
<p align="center">
  <a href="https://github.com/scitex-ai/scitex-hub/actions/workflows/pytest-matrix-on-ubuntu-py3-11-3-12-3-13.yml"><img src="https://img.shields.io/github/actions/workflow/status/scitex-ai/scitex-hub/pytest-matrix-on-ubuntu-py3-11-3-12-3-13.yml?branch=develop&label=tests" alt="tests"></a>
  <a href="https://github.com/scitex-ai/scitex-hub/actions/workflows/import-smoke-on-ubuntu-py3-12.yml"><img src="https://img.shields.io/github/actions/workflow/status/scitex-ai/scitex-hub/import-smoke-on-ubuntu-py3-12.yml?branch=develop&label=install-check" alt="install-check"></a>
  <a href="https://github.com/scitex-ai/scitex-hub/actions/workflows/scitex-hub-quality-audit-on-ubuntu-latest.yml"><img src="https://img.shields.io/github/actions/workflow/status/scitex-ai/scitex-hub/scitex-hub-quality-audit-on-ubuntu-latest.yml?branch=develop&label=quality" alt="quality"></a>
  <a href="https://codecov.io/gh/scitex-ai/scitex-hub"><img src="https://img.shields.io/codecov/c/github/scitex-ai/scitex-hub/develop?label=cov" alt="cov"></a>
</p>
<!-- scitex-badges:end -->

> **Beta.** Core features work and are under active development. Data formats
> and APIs may change between releases; keep separate backups of important work.

---

## Problem and Solution

| # | Problem | Solution |
|---|---------|----------|
| 1 | **Fragmented tools** — literature, writing, analysis and figures live in separate applications, so neither people nor AI agents see the whole project. | **One workspace** — Scholar, Writer, FigRecipe, Live Paper, Console and Files share one project filesystem in a single Django platform. |
| 2 | **No custom tooling** — each lab needs domain tools, and building them means rebuilding login, permissions, storage and compute. | **App platform** — researchers create, install and publish apps that the hub mounts with project-scoped permissions, storage and jobs. |
| 3 | **Unverifiable papers** — manuscripts, code, data and environments are rarely tied together, so reviewers cannot check claims. | **Provenance in the project** — the hub provisions a Clew store per project, and Live Paper shows each claim with its evidence. |
| 4 | **Vendor lock-in** — hosted research platforms own the data, the pricing and the rules. | **Self-hosted and open** — run it on a laptop, a lab server or the cloud under AGPL-3.0. |

## Quick Start

```bash
git clone https://github.com/scitex-ai/scitex-hub.git
cd scitex-hub
make start          # start the development stack with Docker
make help           # list the other targets
```

Open http://localhost:8000. The local Gitea listens on http://localhost:3001.
The development test user's password is printed by `init_test_user` on first
run, or set `SCITEX_HUB_TEST_USER_PASSWORD` to choose it.

<p align="center"><img src="docs/images/screenshot-writer.png" alt="Writer" width="100%"></p>
<p align="center"><sub><b>Figure 1.</b> Writer edits and compiles LaTeX manuscripts.</sub></p>

<p align="center"><img src="docs/images/screenshot-scholar.png" alt="Scholar" width="100%"></p>
<p align="center"><sub><b>Figure 2.</b> Scholar finds literature, enriches BibTeX and manages PDFs.</sub></p>

<p align="center"><img src="docs/images/screenshot-apps.png" alt="Apps" width="100%"></p>
<p align="center"><sub><b>Figure 3.</b> The Apps view links every module of a project.</sub></p>

## Installation

The platform is deployed from a checkout with Docker:

```bash
make start                  # development (default)
make ENV=prod start         # production
make ENV=prod status        # health check
```

Environment files live in `deployment/docker/envs/`; copy `.env.example` and
fill in your own values (see [deployment/docker/envs/README.md](deployment/docker/envs/README.md)).
Production releases follow the [deployment runbook](src/scitex_hub/_skills/scitex-hub/12_deployment-production.md).

The `scitex-hub` CLI and MCP server are published on PyPI:

```bash
uv pip install "scitex-hub[all]"
```

Requires Python >= 3.11. App developers do not need the hub; they build on
[scitex-sdk](https://github.com/scitex-ai/scitex-sdk) (`scitex-sdk app init`).

## Architecture

```mermaid
flowchart TB
    Browser["Browser / agent"] --> Hub["scitex-hub (Django)"]
    Hub -->|/apps/&lt;name&gt;/| Apps["Workspace apps<br/>built-in + pip-installed plugins"]
    Hub --> Infra["Infra apps<br/>accounts, projects, platform API, MCP"]
    Infra --> Services["PostgreSQL · Gitea · Docker / Apptainer"]
```

<p align="center"><sub><b>Figure 4.</b> The hub serves workspace apps under <code>/apps/</code> and backs them with accounts, projects, storage, jobs and Git hosting.</sub></p>

- **Workspace apps** (`apps/workspace/`): project browser, files, console, store, docs and the mounts for Scholar, Writer, FigRecipe and Live Paper.
- **Plugin apps**: packages that declare a `scitex.apps` entry point are mounted generically under `/apps/<name>/` once the Hub offers them by name (`config/settings/_offered_apps.py` or `SCITEX_HUB_OFFERED_APPS`).
- **Infra apps** (`apps/infra/`): accounts, auth, organizations, projects, the platform API (DataStore, FileVault, JobQueue) and the hosted MCP endpoint.
- **Interface docs**: the [interface documentation dispatcher](docs/architecture/interface-documentation.md) composes installed package docs and SDK Web API declarations.

## Five Interfaces

| Interface | Entry point |
|---|---|
| Python API | `import scitex_hub` (`CloudClient`, `get_environment`, `health_check`, `DockerManager`); `scitex-hub list-python-apis` |
| CLI | `scitex-hub --help-recursive` (projects, apps, workspace sync, Gitea, Docker, status) |
| MCP | `scitex-hub mcp start` locally, `scitex-hub mcp list-tools` for the catalog; a running hub serves hosted MCP at `/api/v1/mcp` for API keys |
| Web API | `/docs/web-api/` on a running hub lists installed packages' Web API docs |
| Skills | `scitex-hub skills list`; sources in [src/scitex_hub/_skills/scitex-hub/](src/scitex_hub/_skills/scitex-hub/SKILL.md) |

<p align="center"><sub><b>Table 1.</b> Ways to reach scitex-hub. <code>scitex-hub mcp install</code> prints MCP client configuration.</sub></p>

## SciTeX Ecosystem

```mermaid
flowchart LR
    sdk["scitex-sdk"] -->|plugin mount contract,<br/>creator wizard, hosted MCP| hub["<b>scitex-hub</b>"]
    hub -->|mounts at /apps/live-paper/| lp["scitex-live-paper"]
    hub -->|mounts at /apps/&lt;name&gt;/| leaves["Leaf apps<br/>scitex-writer · scitex-scholar · figrecipe"]
    hub -->|provisions a per-project store| clew["scitex-clew"]
    dev["scitex-dev"] -->|scheduled jobs, docs + skills dispatch| hub
```

<p align="center"><sub><b>Figure 5.</b> scitex-hub and the packages it is most often used with.</sub></p>

- **scitex-sdk** owns the app contract, shared UI, creator wizard and hosted MCP transport; the hub imports them and supplies host capabilities.
- **scitex-live-paper** owns the paper viewer; the hub resolves the project bundle and mounts the leaf's URLs at `/apps/live-paper/`.
- **Leaf apps** own their domain logic and GUI; the hub mounts them and enforces tenancy through each app's mount policy.
- **scitex-clew** decides a project's provenance stores; the hub calls it to provision them the first time a project needs one.
- **scitex-dev** runs the hub's periodic jobs through its job and host-placement entry points and dispatches the hub's docs and skills.

## Part of SciTeX

`scitex-hub` is part of [**SciTeX**](https://scitex.ai). The umbrella installs
it with `pip install "scitex[hub]"`. Contributions are welcome; see
[CONTRIBUTING.md](CONTRIBUTING.md).

>Four Freedoms for Scientific Research
>
>0. The freedom to **run** your research anywhere — your machine, your terms.
>1. The freedom to **study** how every step works — from raw data to final manuscript.
>2. The freedom to **redistribute** your workflows, not just your papers.
>3. The freedom to **modify** any module and share improvements with the community.
>
>License: AGPL-3.0-only.

---

<p align="center">
  <a href="https://scitex.ai" target="_blank"><img src="static/shared/images/scitex_logos/scitex-icons/scitex-icon-navy-inverted.png" alt="SciTeX" width="40"/></a>
</p>
