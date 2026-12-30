# Watch page (`/demos/library/`)

Videos, pictures and articles in one grid, on the development site only
(`settings.SCITEX_ENV`); every other site answers 404. The demo videos of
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
      "file": {"en": "film.en.mp4", "ja": "film.ja.mp4"},
      "captions": {"en": "film.en.vtt", "ja": "film.ja.vtt"},
      "picture": "film.jpg"
    }
  ]
}
```

- `id`, `kind`, `category`, `title` and `file` are required. `id` is the address
  of the piece: letters, digits, dots and hyphens.
- `kind`: `video` (MP4), `picture`, or `article` (a Markdown file).
- `category`: `guides`, `stories`, `ai-agents`, `hub`, `python`, `pictures`,
  `articles`, or one of your own, named under `categories`.
- `title`, `description`, `file` and `captions`: one value, or one per language.
- `picture`: 16:9, at least 1280 pixels wide. A `picture` piece can do without it.

The page names an entry it cannot show and why, and shows all the others.
Everyone who has the address can read the files in `media/videos/`.
