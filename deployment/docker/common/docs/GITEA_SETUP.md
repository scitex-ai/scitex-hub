# Gitea Setup

Django-Gitea integration is automatic.

## What Happens Automatically

- Django user created → Gitea user created
- Django project created → Gitea repo created
- Django user deleted → Gitea user deleted

## Config

In `SECRETS/.env.dev`:

```bash
SCITEX_HUB_GITEA_URL_DEV=http://gitea:3000
SCITEX_HUB_GITEA_TOKEN_DEV=<token>
```

## Generate Token

```bash
docker exec -u git scitex-hub-dev-gitea-1 gitea admin user generate-access-token \
  --username admin \
  --token-name "django-token" \
  --scopes "write:admin,write:repository,write:user"
```

## Keys in pushes (off until you turn it on)

`../gitea/hooks/pre-receive` asks the Hub about every push before Gitea accepts
it. Into a public project, a push that brings in an API key, a token or a
private key is stopped, with the file, the line and what to do. Into a private
project it is let in, and the owner gets a mail. Gitea's own hooks run as
before.

Turn it on:

1. Set `SCITEX_HUB_GITEA_WEBHOOK_SECRET` for the Hub, if it is not set yet.
2. Write `/data/gitea/push-check.conf` in the Gitea container. It must belong
   to the user `git`, with mode 600. The Git server started by SSH has no
   container environment, so these values cannot come from there:

   ```bash
   hub_url=http://django:8000
   gitea_url=http://127.0.0.1:3000
   secret='<the value of SCITEX_HUB_GITEA_WEBHOOK_SECRET>'
   ```

3. Check, as `git` in the container, that the Hub answers. 403 is right here
   (the call is not signed); anything else means that no public project could
   be pushed to:

   ```bash
   curl -s -o /dev/null -w '%{http_code}\n' -X POST http://django:8000/api/gitea/webhook/push-check/
   ```

4. Add to the `gitea` service in the compose file, and start it again:

   ```yaml
   volumes:
     - ../common/gitea/hooks:/etc/scitex-git-hooks:ro
   environment:
     - GITEA__git_0X2E_config__core_0X2E_hooksPath=/etc/scitex-git-hooks
   ```

5. Push a commit with a made-up key into a public test project. It must be
   stopped. Push one without a key. It must arrive, and Gitea must show it.

Turn it off, in this order. Gitea keeps the setting in its Git configuration
after the environment variable is gone, and without the folder no hook would
run, Gitea's own included:

1. Take the environment variable out, and start `gitea` again.
2. `docker exec -u git -e HOME=/data/gitea/home <container> git config --global --unset core.hooksPath`
3. Take the volume out.

When the Hub does not answer (5 s to connect, 90 s in all), pushes into public
projects are not accepted, and the user is told to try again. Pushes into
private projects are let in; they are not checked later.
One push may hold 200 MB of changed text; a larger one must be split. Files
above 5 MB, binary files and Git LFS files are not read.

## Access

http://localhost:3001
