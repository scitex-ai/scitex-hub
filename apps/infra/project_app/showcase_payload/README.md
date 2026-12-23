# Example paper

A small project that shows how a number in a paper leads back to the file it
came from. It is an example, not a research result.

## Where the data come from

`data/sample.csv` holds eight made-up pairs of a dose and a response. Nothing
was measured. The table is the sample table of the SciTeX starter analysis.

## Where the numbers come from

The two numbers in the paper, 0.8 and 7.9, are the lowest and the highest
response in that table. They were computed by one real run of
`scripts/analyze_sample.py` on 23 December 2026
(session `2026Y-12M-23D-23h40m34s_bbOt`). The run

1. read `data/sample.csv`,
2. drew `figures/sample_plot.png`,
3. wrote `results/sample_summary.json`, and
4. registered both numbers with that file as their source.

SciTeX Clew recorded the files that the run read and wrote, with their SHA-256
hashes. After the run, SciTeX Writer made the PDF and SciTeX Clew checked the
numbers and the figure against their files.

The analysis does not run again when you open this project. The Live Paper only
compares the files with their recorded hashes.

## Files

| Path | What it is |
|---|---|
| `data/sample.csv` | the table |
| `config/` | the paths, and the numbers that the script registers |
| `scripts/analyze_sample.py` | the analysis |
| `scripts/analyze_sample_out/` | what the run wrote |
| `figures/`, `results/` | links to those files |
| `manuscript.pdf` | the paper |
| `claims.json`, `evidence-report.json` | the registered numbers and their record |
| `figz/`, `pdf-anchors.json`, `citation-verification.json` | what the Live Paper needs to show them in the PDF |
