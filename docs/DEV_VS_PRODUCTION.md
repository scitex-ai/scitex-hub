# Development and production

How the two environments of a Hub differ. Hosts and addresses are yours to
choose; the settings are in `deployment/docker/envs/.env.example`.

| | Development | Production |
|---|---|---|
| Files | `deployment/docker/docker_dev/` | `deployment/docker/docker_prod/` |
| Settings file | `deployment/docker/envs/.env.dev` | `deployment/docker/envs/.env.prod` |
| Web server | Django `runserver`, reloads on change | Daphne behind nginx |
| Code | mounted from the checkout | built into the image |
| Image | one stage, with developer tools | several stages, small |
| Container user | root | `scitex` (uid 1000) |
| Way in | `http://127.0.0.1:8000` | your domain, for example through a Cloudflare tunnel |
| Cookies | HTTP | HTTPS only |
| Citation service | another host or none | `crossref` container |
| Celery workers | 4 | 8 |

## Ports

| Port | Development | Production | For |
|---|---|---|---|
| 8000 | yes | inside only | Django |
| 5173 | yes | no | Vite |
| 5678 | yes | no | debugger |
| 2200 | yes | yes | SSH gateway of the workspaces |
| 2222 | yes | yes | Gitea over SSH |

Keep the development ports on `127.0.0.1` or your own network.

## Only in development

Hot reload, the debugger, Vite's module replacement, logging of every database
query, and volumes that keep package caches between builds.

## Scholar search order

URL, local CrossRef, Semantic Scholar, CrossRef, OpenAlex, PubMed, arXiv. When
several answer, their data are merged with this priority: URL, local CrossRef,
CrossRef, OpenAlex, Semantic Scholar, PubMed and arXiv.
