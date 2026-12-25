# Quick Start

Get started with the SciTeX Scholar API in minutes.

Create a key under **Settings > API keys** and export it:

```bash
export SCITEX_API_KEY="scitex_..."
```

Searching works without a key too, at a small per-IP allowance. A key raises
that allowance, and BibTeX enrichment always needs one.

## Your First Search

Search for papers about "machine learning":

```bash
curl "{{ api_base_url }}/api/v1/scholar/papers?q=machine+learning" \
  -H "Authorization: Bearer $SCITEX_API_KEY"
```

The papers are in `data`. When `has_more` is true, pass `next_cursor` back as
`cursor` to get the next page:

```bash
curl "{{ api_base_url }}/api/v1/scholar/papers?q=machine+learning&limit=10&cursor=<next_cursor>" \
  -H "Authorization: Bearer $SCITEX_API_KEY"
```

## Narrow the Search

Search only PubMed and arXiv, published 2020-2024:

```bash
curl "{{ api_base_url }}/api/v1/scholar/papers?q=cancer&sources=pubmed,arxiv&year_min=2020&year_max=2024" \
  -H "Authorization: Bearer $SCITEX_API_KEY"
```

## Enrich a BibTeX File

Add DOIs, abstracts and citation counts to your references. The key needs the
**Enrich BibTeX** permission (scope `scholar:bibtex-entries:write`), and every
write carries an `Idempotency-Key`. Cite keys are kept.

```bash
jq -Rs '{bibtex: .}' references.bib |
curl -X POST "{{ api_base_url }}/api/v1/scholar/bibtex-entries/enrich" \
  -H "Authorization: Bearer $SCITEX_API_KEY" \
  -H "Idempotency-Key: $(uuidgen)" \
  -H "Content-Type: application/json" \
  --data-binary @- | jq -r '.data.bibtex' > references-enriched.bib
```

One call takes at most 50 entries (200 KB). Entries that are not looked up
within 30 seconds come back unchanged; `data.timed_out` counts them.

## Python Example

```python
import os
import uuid

import requests

base = "{{ api_base_url }}/api/v1/scholar"
headers = {"Authorization": f"Bearer {os.environ['SCITEX_API_KEY']}"}

# Search
page = requests.get(
    f"{base}/papers",
    params={"q": "neural networks", "limit": 10, "sources": "pubmed,arxiv"},
    headers=headers,
).json()
for paper in page["data"][:5]:
    print(f"- {paper['title']} ({paper['year']}) - {paper['citation_count']} citations")

# Enrich
with open("references.bib") as f:
    answer = requests.post(
        f"{base}/bibtex-entries/enrich",
        json={"bibtex": f.read()},
        headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
    ).json()
print(answer["data"]["bibtex"])
```

The same operations are MCP tools (`scholar_papers_list`,
`scholar_bibtex_entries_enrich`). An AI assistant finds them at
`{{ api_base_url }}/api/v1/mcp/few`; `{{ api_base_url }}/api/v1/mcp` lists
every tool. They can also be
called with `scitex-sdk api call scholar.papers.list -p q="neural networks"`.

## Search Parameters

| Parameter | Example | Description |
|-----------|---------|-------------|
| `q` | `machine+learning` | Search query (required) |
| `limit` | `50` | Page size (default: 20, max: 100) |
| `cursor` | `<next_cursor>` | The next page |
| `sources` | `pubmed,arxiv` | Data sources to search |
| `year_min`, `year_max` | `2020` | Publication-year bounds |

## Available Sources

| Source | Description |
|--------|-------------|
| `pubmed` | Biomedical literature |
| `arxiv` | Physics, math, CS preprints |
| `semantic` | Semantic Scholar |
| `crossref` | DOI metadata |
| `openalex` | Open scholarly metadata |

## Legacy Endpoint

`GET /api/v1/scholar/search/` (with `format=bibtex|csv|text`) still answers
until its announced sunset. Its responses carry `Deprecation` and a
`Link: rel="successor-version"` header naming `/api/v1/scholar/papers`.

## Next Steps

- [API Reference](../api/scholar.md) - Full parameter documentation
- [Export Formats](../guides/export-formats.md) - Detailed format examples
- [Authentication](../guides/authentication.md) - Get higher rate limits
