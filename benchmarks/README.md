# SpecLoom benchmark

Twenty reference ideas (`ideas.yaml`) run end to end through a live SpecLoom. The report answers the question a
platform architect asks first: *does it actually deliver, how often do gates pass first time, and what does it cost?*

| Metric | Meaning |
|---|---|
| delivery rate | share of ideas whose run passed every gate and deployed |
| first-time gate pass rate | gates that passed without a fix loop |
| task loops / fix loops | how much self-correction was needed |
| median minutes / cost | per delivered idea (cost marked `*` when partly estimated) |

```bash
docker compose up -d
python benchmarks/run.py --harness claude_code --target local --limit 5      # quick
python benchmarks/run.py --harness claude_code --target railway --approve    # full, with review path
```

Reports are written to `benchmarks/results/` as JSON and Markdown. In CI, run the **Benchmark** workflow manually
(it needs model and cloud secrets). A simulated run only proves the pipeline mechanics, not output quality.
