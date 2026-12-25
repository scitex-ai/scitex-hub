# Dev django overlays

Dev django is recreated by several agents. Each one used to rebuild the compose
`-f` list by hand from the running container's label, and one such rebuild lost
the last file, another agent's Writer bind (2026-12-12). Now the list is defined
by files on disk, and one command recreates django from it.

## Layout

```
<overlays>/   (`overlays` in `dev_django_overlays.py`)
├── base-config-files.txt        the base compose files, one per line
├── live-paper.compose.json      one overlay per role
├── writer.compose.json
└── <role>.compose.json.prev-*   earlier versions, kept by `apply`
```

A role file is an ordinary compose override with one extension block. Compose
ignores `x-` keys.

```json
{"x-scitex-overlay": {"role": "live-paper", "distribution": "scitex-live-paper", "version": "0.5.39"},
 "services": {"django": {"volumes": [...]}}}
```

## Use

```bash
python3 deployment/dev/dev_django_overlays.py show
python3 deployment/dev/dev_django_overlays.py apply --role live-paper --file /path/new.compose.json
```

`apply`:

1. takes the compose lock, waiting up to 30 minutes;
2. refuses unless django is healthy;
3. records every role's installed version;
4. installs the file as the role's file, keeping the previous one;
5. writes the ROLLBACK-1204 entry;
6. recreates django with the base files plus every role file.

It then fails loudly in any of these cases:

- the container runs a different list than the one built, for example one entry lost;
- another role's distribution changed version;
- the role did not reach the version its file declares.

Tests: `tests/deployment/test_dev_django_overlays.py`.

## One-time migration (not done yet)

1. Write `base-config-files.txt`: the current container's list without the ad-hoc role overlays.
2. Turn each role overlay into a role file: the Live Paper overlay, and the Writer `/scitex-writer` bind with `/opt/seri-review-site`.
3. Run `show`. It must report that the running container matches.
4. From then on, recreate only with `apply`.
