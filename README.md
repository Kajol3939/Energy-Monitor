# Energy Monitor — portable news retrieval pilot

Public backend repository. The editable dashboard master remains in ChatGPT Library; dashboard/template.html is its deployment template. GitHub generates the full dashboard on every successful refresh. The archive is seeded from the 23 December 2026 Library edition (2,716 article rows; 31 configured sources), including existing category, AI selection and event grouping metadata.

## Run / review

1. Open **Actions → Energy Monitor - pilot refresh** and inspect the first push-triggered run. Use **Run workflow** to run all sources or priority sources again.
2. Inspect the resulting data/snapshot.json, data/headlines.csv, data/coverage.csv and the run logs. Download the full snapshot JSON from the repository or workflow artifact.
3. Enable GitHub Pages once in Settings → Pages → Build and deployment → Source: GitHub Actions. Each successful refresh then deploys the validated HTML as index.html to https://kajol3939.github.io/Energy-Monitor/. Until Pages is enabled, download dashboard/Energy_Monitor.html or use the workflow artifact. No GitHub token goes into the dashboard or browser storage. The site and repository are public; never commit confidential data or credentials.
4. All-source runs are enabled by default at minutes 7 and 37 UTC (07 and 37 minutes past each hour IST). In Settings → Secrets and variables → Actions → Variables, set ENERGY_MONITOR_DISABLE_SCHEDULE to true to pause them if needed. Cron runs are not an exact real-time SLA.
5. Optional indexed fallback: configure a licensed Brave Search API key as the repository **secret** BRAVE_SEARCH_API_KEY (API usage may cost money). No key is needed for public publisher discovery. Without that key the source notes disclose the missing indexed fallback. Never store keys in files or share them publicly.

## Data contract

- data/seed.json.gz is a portable initial snapshot. No database required.
- data/snapshot.json is a versioned, self-contained JSON snapshot (articles and edition). The CSVs derive from that snapshot.
- data/mirror/manifest.json contains a SHA-256 and a list of base64/gzip chunks for authenticated read-only synchronisation to a Library frontend. Read all chunks from the **same commit** and validate before replacing a frontend edition.
- The workflow commits validated outputs together; concurrency protects against overlapping writes, and a push failure leaves the last published files intact. A no-fresh-evidence run retains the previous edition timestamp.
- The collector is independent of GitHub Actions: install requirements and run python collector.py --mode all locally or on another scheduler.

## Pilot scope / known gaps

All 31 configured primary sources are attempted in the full cycle; 19 priority sources in the fast cycle. It reads public RSS/Atom, explicitly dated JSON-LD and article metadata, and uses bounded direct candidate checks and optional indexed searches; it does not bypass authentication or paywalls. English headlines and publication dates are conservatively validated. Existing archive and editorial metadata are preserved; new additions receive canonical-URL deduplication, rule-based categories, backend event-level grouping and provisional materiality/peer/regulatory flags. Event grouping is recalculated for the entire archive on every refresh, using seven-day headline matching, normalized project names, company/region and transaction/milestone cues, capacity and currency-aware comparisons, plus preserved reviewed same/separate-event decisions in data/editorial_groups.json. The frontend uses the backend groups in all tabs; the browser heuristics only apply to older editions and locally imported items. This is conservative headline-based matching, not a full-text semantic AI model; ambiguous cases can still need editorial review. Full individual channel/pagination reconciliation, supplemental peer and UK/Norway regulatory search, historical gap recovery, publisher-specific route tuning and commercial feeds need further validation. Generic partial results are never reported as fully checked. Source-access restrictions and skipped fallback routes are logged. GitHub Pages deployment is conditional on repository Pages activation.

GitHub Actions handles both retrieval and HTML publication in one atomic commit. No ChatGPT scheduled synchronisation is needed for the GitHub-delivered dashboard. Edit the design in ChatGPT on demand and update dashboard/template.html when requested; it is independent of the data. The Library master is an editable backup, not an automatically refreshed edition. Existing shortlist remains browser-local; persistence across downloaded paths and browsers is not guaranteed. The public Pages site only contains the validated dashboard HTML; keep credentials in repository secrets.
