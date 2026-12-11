# Fleet watchdog

The `Fleet watchdog` workflow (`.github/workflows/fleet-watchdog.yml`, every 6 hours and on manual dispatch) raises one alert when the default branch of any public repo is red. It runs `scripts/fleet_watchdog.py`, which uses only the Python standard library and the built-in `GITHUB_TOKEN`.

- **What counts as red:** for each workflow of a public, non-archived, non-fork repo, the two newest completed `push` runs on the default branch both failed. Cancelled and skipped runs, scheduled and pull request runs are ignored, and so are the watchdogs themselves, Scorecard and Dependabot or auto-merge workflows. A red workflow whose newest failure is older than 60 days is treated as abandoned.
- **The alert:** a single issue titled `Fleet watchdog: main is red` in this repo, whose body is a table of red repos (workflow, latest failed run, failing since). It is opened when something is red, edited in place on later runs and closed with a comment when everything is green again. If some repos cannot be read, the issue is never closed on partial data.
- **Cost:** one list call plus one runs call per repo, far below the 1000 requests per hour limit of the token.
- **Dry run:** `GITHUB_TOKEN=$(gh auth token) python scripts/fleet_watchdog.py --dry-run` prints the table without touching any issue.
