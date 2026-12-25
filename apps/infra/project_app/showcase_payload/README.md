# Example paper

A small project that shows how a number in a paper leads back to the file it
came from. It is an example, not a research result.

## Where the data come from

`data/sample.csv` holds eight made-up pairs of a dose and a response. Nothing
was measured. The table is the sample table of the SciTeX starter analysis.

`data/seedlings.csv` holds made-up heights of seedlings under two lamps, A and
B. No plant was grown: `scripts/make_seedlings.py` drew the heights at random,
with a fixed seed and with a higher mean for lamp B (`config/COMPARISON.yaml`).

## Where the numbers come from

The numbers 0.8 and 7.9 are the lowest and the highest response in
`data/sample.csv`. They were computed by one real run of
`scripts/analyze_sample.py` on 25 December 2026
(session `2026Y-12M-25D-04h43m15s_NwzY`). The run

1. read `data/sample.csv`,
2. drew `figures/sample_plot.png`,
3. wrote `results/sample_summary.json`, and
4. registered both numbers with that file as their source.

The numbers of the comparison come from one run of
`scripts/compare_seedlings.py` on the same day
(session `2026Y-12M-25D-04h43m44s_IkSy`). The run

1. read `data/seedlings.csv`, which an earlier run
   (session `2026Y-12M-25D-04h43m41s_8Rua`) had written,
2. compared the two lamps with Welch's t test (SciTeX Stats),
3. wrote `results/seedling_comparison.json` with the numbers and
   `results/seedling_test_report.json` with the full report of the test,
4. drew `figures/seedling_comparison.png`, and
5. registered the numbers in the text with `results/seedling_comparison.json`
   as their source.

Why this test: each seedling stands under only one lamp, so the two groups are
independent; the heights come from normal distributions; and Welch's test does
not need the two groups to spread equally.

SciTeX Clew recorded the files that the runs read and wrote, with their SHA-256
hashes. After the runs, SciTeX Writer made the PDF and SciTeX Clew checked the
numbers and the figures against their files.

The analysis does not run again when you open this project. The Live Paper only
compares the files with their recorded hashes.

## Files

| Path | What it is |
|---|---|
| `data/sample.csv`, `data/seedlings.csv` | the tables |
| `config/` | the paths, the settings, and the numbers that the scripts register |
| `scripts/analyze_sample.py` | the first analysis |
| `scripts/make_seedlings.py` | makes up the seedlings |
| `scripts/compare_seedlings.py` | the comparison and its test |
| `scripts/*_out/` | what each run wrote |
| `figures/`, `results/` | links to those files |
| `manuscript.pdf` | the paper |
| `claims.json`, `evidence-report.json` | the registered numbers and their record |
| `figz/`, `pdf-anchors.json`, `citation-verification.json` | what the Live Paper needs to show them in the PDF |
