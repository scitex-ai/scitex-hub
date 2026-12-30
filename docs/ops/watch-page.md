# Watch page (`/demos/library/`)

Videos, pictures and articles in one grid, on the development site only
(`settings.WATCH_PAGE_OPEN`, true only where `SCITEX_HUB_ENV` names development);
every other site, and one where the variable is missing, answers 404. The demo videos of
`/demos/` are always in it (`apps/infra/public_app/data/watch_demos.json`).

## Add a piece

No release and no restart: the next page load shows it.

1. Copy its files into `media/videos/watch/` of the development site.
2. Add one entry to `pieces.json` in the same folder. The first entry is shown first.

```json
{
  "categories": {"nature": {"en": "Nature", "ja": "自然"}},
  "pieces": [
    {
      "id": "short-film",
      "kind": "video",
      "category": "nature",
      "title": {"en": "A short film", "ja": "短い映像"},
      "description": {"en": "What it shows.", "ja": "内容の説明。"},
      "length": "1:20",
      "shows": "figrecipe 0.14.0",
      "made": "2026-01-22",
      "file": {"en": "film.en.mp4", "ja": "film.ja.mp4"},
      "captions": {"en": "film.en.vtt", "ja": "film.ja.vtt"},
      "picture": "film.jpg"
    }
  ]
}
```

- `id`, `kind`, `category`, `title` and `file` are required. `id` is the address
  of the piece: letters, digits, dots and hyphens.
- `kind`: `video` (`.mp4`), `picture` (`.png`, `.jpg`, `.jpeg`, `.webp`, `.gif`,
  `.avif`; no `.svg`, which can hold a script), or `article` (`.md`). Captions
  are `.vtt`. An entry with another file is named on the page and left out.
- `category`: `guides`, `stories`, `ai-agents`, `hub`, `python`, `pictures`,
  `articles`, or one of your own, named under `categories`.
- `title`, `description`, `file` and `captions`: one value, or one per language.
- `shows` and `made` are optional: what the piece presents, as a name and its
  version (`"figrecipe 0.14.0"`, `"SciTeX Hub 0.11.5"`), and the day it was made
  (`"2026-01-22"`). Write only what you know; an empty one shows nothing.
- `picture`: 16:9, at least 1280 pixels wide. A `picture` piece can do without it.

The page names an entry it cannot show and why, and shows all the others.
Everyone who has the address can read the files in `media/videos/`.

## Versions

- The page shows its own version and date beside the heading: `PAGE_VERSION` in
  `apps/infra/public_app/watch_library.py`. Raise it with every change of the page.
- A piece is marked "older version" when `shows` names a version before the
  one this site runs: the installed package of that name, or the Hub's own
  version for `SciTeX Hub`. Where that cannot be told there is no mark.
- For the demo videos, `shows` is in `watch_demos.json` and the day is the
  `date` of the video catalog (`views/pages_data.py`), unless `made` is given.
- Every category button shows how many pieces it holds.
