# Secret keeper approval page

`/security/keeper/review/` lets the operator approve or refuse requests for fleet
secrets; `/security/keeper/` shows past ones. Both need an active superuser: any
other signed-in account gets 403. The keeper runs on its own server; the page reaches
it over SSH. Until that is configured the page says "Keeper not connected" and
the rest of the site is unaffected.

## Wiring

| Piece | Where |
|---|---|
| Page and setting parser | `config/keeper_review.py`, `config/settings/_keeper_console.py` |
| Command that reaches the keeper | `SCITEX_SECURITY_KEEPER_REVIEW_RELAY` in the private env file |
| Private key | `SCITEX_HUB_KEEPER_REVIEW_KEY_HOST_FILE` -> `/run/secrets/scitex-hub-keeper-review-key` |
| SSH config | `SCITEX_HUB_KEEPER_REVIEW_SSH_CONFIG_HOST_FILE` -> `/run/secrets/scitex-hub-keeper-review-ssh-config` |
| Keeper host key | `SCITEX_HUB_KEEPER_REVIEW_KNOWN_HOSTS_HOST_FILE` -> `/run/secrets/scitex-hub-keeper-review-known-hosts` |

The key can only list, approve or refuse requests: the keeper forces that one
command for it. Approving also needs the operator's authenticator code, so the
key alone approves nothing.

## Provisioning (on the deployment host)

Run beside the private env file. The private key never leaves this host; only
the `.pub` file goes to the keeper. The web process runs as uid 1000.

```bash
umask 077
ssh-keygen -q -t ed25519 -N '' -C scitex-hub-keeper-review -f keeper_review_key
sudo chown 1000 keeper_review_key
cat keeper_review_key.pub      # public: give this line to the keeper's setup
```

`keeper_review_ssh_config` (replace KEEPER_ADDRESS and KEEPER_USER):

```
Host scitex-keeper-review
    HostName KEEPER_ADDRESS
    AddressFamily inet
    User KEEPER_USER
    IdentityFile /run/secrets/scitex-hub-keeper-review-key
    IdentitiesOnly yes
    UserKnownHostsFile /run/secrets/scitex-hub-keeper-review-known-hosts
    StrictHostKeyChecking yes
    BatchMode yes
    ConnectTimeout 10
```

KEEPER_ADDRESS is the IPv4 address itself, not a host name, and `AddressFamily
inet` keeps it that way: the keeper's firewall allows only the IPv4 address this
host connects from.

`keeper_review_known_hosts` holds one line, `KEEPER_ADDRESS ssh-ed25519 AAAA...`.
Take the key from the fleet's pinned copy or the keeper's console, not from an
unchecked `ssh-keyscan`.

These two files hold nothing secret, but uid 1000 must be able to read them:

```bash
chmod 644 keeper_review_ssh_config keeper_review_known_hosts
```

Then in the private env file:

```
SCITEX_HUB_KEEPER_REVIEW_KEY_HOST_FILE=<absolute path>/keeper_review_key
SCITEX_HUB_KEEPER_REVIEW_SSH_CONFIG_HOST_FILE=<absolute path>/keeper_review_ssh_config
SCITEX_HUB_KEEPER_REVIEW_KNOWN_HOSTS_HOST_FILE=<absolute path>/keeper_review_known_hosts
SCITEX_SECURITY_KEEPER_REVIEW_RELAY=ssh -F /run/secrets/scitex-hub-keeper-review-ssh-config -T scitex-keeper-review
```

Recreate the Django container so the mounts and settings reload.

## Order

Deploy this side first, then set up the keeper, so the page works as soon as the
keeper is ready. The keeper's setup leaves approval by mail on (`mail_replies:
true`). Turn it off, if at all, only after a request was approved on the page.

The keeper admits this key from one address only: the public IPv4 address the
web container connects from. Measure it inside the container:

```bash
curl -s -4 https://api.ipify.org
```
