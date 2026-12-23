# Energy Monitor — portable news retrieval pilot

Private backend repository. The editable dashboard master remains in ChatGPT Library; dashboard/template.html is its deployment template. GitHub generates the full private dashboard on every successful refresh. The archive is seeded from the 23 December 2026 Library edition (2,716 article rows; 31 configured sources), including existing category, AI selection and event grouping metadata.

## Run / review

1. Open **Actions → Energy Monitor - pilot refresh** and inspect the first push-triggered run. Use **Run workflow** to run all sources or priority sources again.
2. Inspect the resulting data/snapshot.json, data/headlines.csv, data/coverage.csv and the run logs. Download the full snapshot JSON from the repository or workflow artifact.
3. Open dashboard/Energy_Monitor.html in the private repository, choose Download raw file, and open it locally. Alternatively download the workflow artifact. A user needs repository read permission to retrieve the latest file. No GitHub token goes into the dashboard or browser storage. This is a downloadable private dashboard, not a hosted website.
4. Hourly all-source runs are enabled by default at minute 7 UTC. In Settings → Secrets and variables → Actions → Variables, set ENERGY_MONITOR_DISABLE_SCHEDULE to true to pause them if needed. After reviewing compute allowance, optionally set ENERGY_MONITOR_ENABLE_FAST_PRIORITY to true for priority checks at minutes 22, 37 and 52. Cron runs are not an exact real-time SLA.
5. Optional indexed fallback: configure a licensed Brave Search API key as the repository **secret** BRAVE_SEARCH_API_KEY (API usage may cost money). No key is needed for public publisher discovery. Without that key the source notes disclose the missing indexed fallback. Never store keys in files or share them publicly.

## Data contract

- data/seed.json.gz is a portable initial snapshot. No database required.
- data/snapshot.json is a versioned, self-contained JSON snapshot (articles and edition). The CSVs derive from that snapshot.
- data/mirror/manifest.json contains a SHA-256 and a list of base64/gzip chunks for authenticated read-only synchronisation to a Library frontend. Read all chunks from the **same commit** and validate before replacing a frontend edition.
- The workflow commits validated outputs together; concurrency protects against overlapping writes, and a push failure leaves the last published files intact. A no-fresh-evidence run retains the previous edition timestamp.
- The collector is independent of GitHub Actions: install requirements and run python collector.py --mode all locally or on another scheduler.

## Pilot scope / known gaps

All 31 configured primary sources are attempted in the full cycle; 19 priority sources in the fast cycle. It reads public RSS/Atom, explicitly dated JSON-LD and article metadata, and uses bounded direct candidate checks and optional indexed searches; it does not bypass authentication or paywalls. English headlines and publication dates are conservatively validated. Existing archive and editorial metadata are preserved; new additions receive canonical-URL deduplication, rule-based categories, conservative exact-headline grouping and provisional materiality/peer/regulatory flags. This is **not** a complete editorial AI or semantic event-deduplication replacement. Full individual channel/pagination reconciliation, supplemental peer and UK/Norway regulatory search, historical gap recovery, publisher-specific route tuning and commercial feeds need further validation. Generic partial results are never reported as fully checked. Source-access restrictions and skipped fallback routes are logged. The private repo is not published with GitHub Pages.

GitHub Actions handles both retrieval and HTML publication in one atomic commit. No ChatGPT scheduled synchronisation is needed for the GitHub-delivered dashboard. Edit the design in ChatGPT on demand and update dashboard/template.html when requested; it is independent of the data. The Library master is an editable backup, not an automatically refreshed edition. Existing shortlist remains browser-local; persistence across downloaded paths and browsers is not guaranteed. The private repository should not be published using public GitHub Pages.
