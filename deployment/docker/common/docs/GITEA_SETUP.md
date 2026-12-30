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
before. A commit that the Hub made and checked itself is not checked again.

The compose files of development and production mount the hooks and start Gitea
through `../gitea/start.sh`, which switches the check on or off at every start.

Turn it on:

1. Set in the env file (`.env.dev`, `.env.prod`):

   ```bash
   SCITEX_HUB_PUSH_CHECK_ENABLED=true
   SCITEX_HUB_GITEA_WEBHOOK_SECRET=<a long random value, if it is not set yet>
   ```

   With the first and without the second, Gitea does not start and says why in
   its log.

2. Start the Hub again (`django`, `celery_worker`), then check from the Gitea
   container that it answers. 403 is right here (the call is not signed);
   anything else means that no public project could be pushed to:

   ```bash
   docker exec -u git <gitea container> \
     curl -s -o /dev/null -w '%{http_code}\n' -X POST http://django:8000/api/gitea/webhook/push-check/
   ```

   On production the address is `http://scitex-hub-prod-django-1:8000/…`: the
   Hub answers only the names it allows, and `django` is not one of them (400).

3. Start Gitea again with the usual compose command: `up -d --no-deps gitea`;
   on production `up -d --no-deps --force-recreate gitea gitea_front`. Its log
   says "Pushes are checked for keys."

4. Push a commit with a made-up key into a public test project. It must be
   stopped. Push one without a key. It must arrive, and Gitea must show it.

Turn it off: set `SCITEX_HUB_PUSH_CHECK_ENABLED=false` and start Gitea again.
Do not take the mounts out while it is on: without the folder no hook would
run, Gitea's own included.

When the Hub does not answer (5 s to connect, 90 s in all), pushes into public
projects are not accepted, and the user is told to try again. Pushes into
private projects are let in; they are not checked later.
One push may hold 200 MB of changed text; a larger one must be split. Files
above 5 MB, binary files and Git LFS files are not read.

## Access

http://localhost:3001
