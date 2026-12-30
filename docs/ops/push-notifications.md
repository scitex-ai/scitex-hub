# Notifications on devices (Web Push)

The Hub can notify a user on a phone or computer with standard Web Push, without a
store account. On an iPhone or iPad this needs iOS 16.4 or later and SciTeX added to
the Home Screen. Users allow, test and remove devices under
**Settings > Profile > Notifications on this device**.

| Piece | Where |
|---|---|
| Tell a user something (any Hub feature) | `apps.infra.push_app.services.notify_user` |
| Devices over the API | `/api/v1/hub/push-subscriptions` (`apps/infra/hub_api/_push_subscriptions.py`) |
| Showing and opening a notification | `static/shared/sw.js` |
| Settings | `config/settings/settings_push.py` |

A notification is readable on a locked screen: it says that something waits, not what.
The Hub sends only to the push services in `PUSH_SERVICE_HOSTS` (Apple, Google,
Mozilla, Microsoft), whatever address a browser gives.

## Switching it on

Without a key the settings section says that notifications are not set up.

1. Make a key beside the private env file, never in the repository. The web and
   worker containers (uid 1000) must be able to read it.

   ```bash
   umask 077
   openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out push_vapid_key.pem
   sudo chown 1000 push_vapid_key.pem
   ```

2. In the private env file:

   ```
   SCITEX_HUB_PUSH_VAPID_KEY_HOST_FILE=<absolute path>/push_vapid_key.pem
   SCITEX_HUB_PUSH_VAPID_CONTACT=mailto:<an address you read>
   ```

   Push services require the contact. Empty means `SCITEX_HUB_SITE_URL`, which must
   then be an https address.

3. Recreate the web and Celery worker containers.

Keep the key. With another key every device must be allowed again.

## Requests on the keeper's approval page

Tells the active administrators who added a device that a request waits on
`/security/keeper/review/`. The notification names neither the key, the reason nor the
request. Approving on the page is unchanged: it needs the keeper's 6 digits.

This is **off by default**. The Hub learns of a request by asking the keeper
(`review.pending`), and each question may open an SSH login there, about 1,440 a day.
Switch it on only when the keeper's owner agreed.

```
SCITEX_HUB_KEEPER_NOTIFY_ENABLED=1
SCITEX_HUB_KEEPER_NOTIFY_INTERVAL_SECONDS=60
```

Then recreate the web, worker and beat containers.

- Nothing is asked while no administrator has a device.
- A lock allows one question at a time, each at most 8 seconds. After a failure the
  next ones come after 2, 4, 8 and then every 15 minutes; the log gets one line when an
  outage starts and one when it ends.
- Each request is announced once. The announced ids are in the database for 30 days.
- `waiting_request_ids()` in `apps/infra/push_app/services/keeper.py` is the only
  place that knows where the news comes from.

### The worker needs its own way to the keeper

In production the question is asked by `celery_worker`, but only the web container
holds the review key. Give the worker a directory with its own files, best with a
second key that the keeper allows only `review.pending`:

```
SCITEX_HUB_KEEPER_NOTIFY_HOST_DIR=<absolute path of the directory>
SCITEX_HUB_KEEPER_NOTIFY_RELAY=ssh -F /run/secrets/scitex-hub-keeper-notify/ssh_config -T scitex-keeper-review
```

`ssh_config` is the file of `keeper-review.md` with `IdentityFile` and
`UserKnownHostsFile` under `/run/secrets/scitex-hub-keeper-notify/`.
