# Environment Configuration

Centralized environment files for SciTeX Hub deployment.

## Files

| File | Purpose | Used By |
|------|---------|---------|
| `.env.dev` | Local development | `docker_dev/`, local Django |
| `.env.staging` | Staging server | `docker-compose.staging.yml` |
| `.env.prod` | Production server | `docker_prod/` |
| `.env.example` | Template with placeholders | New deployments |
| `secrets/cloudflared-tunnel-token` | Prod tunnel token, one line; owner 65532, mode 0400 | `docker_prod/` `cloudflared` (compose `secrets:`) |

## Symlinks

```
project_root/.env          -> deployment/docker/envs/.env.dev
docker_dev/.env            -> ../envs/.env.dev
```

## Usage

### Local Development
```bash
make env=dev start
```

### Staging and Production

Follow the [canonical deployment runbook](../../../src/scitex_hub/_skills/scitex-hub/12_deployment-production.md)
for qualified images, reviewed environment selection, targeted recreation and
rollback. The environment files supply configuration to that owning workflow.

### Browser Reload in Development

`SCITEX_HUB_DJANGO_DEBUG` controls the development settings' DEBUG flag.
`SCITEX_HUB_BROWSER_RELOAD_ENABLED` independently controls injection of the
browser reload worker and defaults to `True`. Set it to `False` for a server
started without a file watcher, such as the baked E2E `--noreload` profile.
DEBUG and strict manifest validation remain enabled in that profile. Normal
interactive development keeps reload enabled; production settings do not add
the development reload middleware.

### Prod cloudflared token file (host step, once per host)

The prod `cloudflared` service reads its tunnel token from a compose file
secret, not from `.env.prod`. Without that file the connector has no token
and cannot register, so create it on the prod host before the first release
that recreates `cloudflared` from this service definition:

```bash
install -d -m 0700 deployment/docker/envs/secrets
# write the token (one line, no trailing newline) without echoing it, then:
sudo chown 65532:65532 deployment/docker/envs/secrets/cloudflared-tunnel-token
sudo chmod 0400 deployment/docker/envs/secrets/cloudflared-tunnel-token
sudo test -s deployment/docker/envs/secrets/cloudflared-tunnel-token && echo TOKEN-FILE-OK
```

Owner 65532 is the distroless nonroot user cloudflared runs as; a compose
file secret is a plain bind mount (no uid or mode remapping outside swarm).
`SCITEX_HUB_CLOUDFLARED_TOKEN_FILE` overrides the path. Do not keep
`TUNNEL_TOKEN` for this service anywhere: `--token` takes precedence over
`--token-file`. Rotating the token means replacing this file, then
`scripts/deploy/compose.sh prod up -d --no-deps --no-build --force-recreate cloudflared`.

## Creating New Environment

1. Copy `.env.example` to `.env.<environment>`
2. Fill in all required values. `SCITEX_HUB_POSTGRES_PASSWORD` has no default:
   Compose refuses to start without it and says so
3. Generate new secrets:
   ```bash
   python3 -c 'import secrets; print(secrets.token_urlsafe(32))'
   ```

## Security

- Never commit actual `.env.*` files (gitignored)
- Only `.env.example` and `README.md` are tracked
- Rotate secrets regularly in production
