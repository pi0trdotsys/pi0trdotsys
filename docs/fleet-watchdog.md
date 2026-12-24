# Fleet watchdog

The `Fleet watchdog` workflow (`.github/workflows/fleet-watchdog.yml`, every 6 hours and on manual dispatch) raises one alert when the default branch of any public repo is red. It runs `scripts/fleet_watchdog.py`, which uses only the Python standard library and the built-in `GITHUB_TOKEN`.

- **What counts as red:** for each workflow of a public, non-archived, non-fork repo, the two newest completed `push` runs on the default branch both failed. Cancelled and skipped runs, scheduled and pull request runs are ignored, and so are the watchdogs themselves, Scorecard and Dependabot or auto-merge workflows. A red workflow whose newest failure is older than 60 days is treated as abandoned.
- **The alert:** a single issue titled `Fleet watchdog: main is red` in this repo, whose body is a table of red repos (workflow, latest failed run, failing since). It is opened when something is red, edited in place on later runs and closed with a comment when everything is green again. If some repos cannot be read, the issue is never closed on partial data.
- **Cost:** one list call plus one runs call per repo, far below the 1000 requests per hour limit of the token.
- **Dry run:** `GITHUB_TOKEN=$(gh auth token) python scripts/fleet_watchdog.py --dry-run` prints the table without touching any issue.

## Branch protection drift

The `Protection drift` workflow (`.github/workflows/protection-drift.yml`, daily and on manual dispatch) keeps the required status checks from rotting silently. It runs `scripts/protection_drift.py` (standard library, built-in `GITHUB_TOKEN`, no admin token): the public `GET /repos/{owner}/{repo}/branches/{branch}` answer already carries `protected` and the required check names.

- **What is reported:** no protection, protection without required checks, a required check that none of the newest 3 default-branch commits or the 2 newest pull requests reports (a renamed job would block every merge), a required check whose name contains a literal `${{` (only a skipped matrix job reports that raw name, so a pull request that runs the matrix waits forever), and `lint / actionlint` or `lint / zizmor` not reporting on the default branch.
- **Exceptions:** repos listed in `protection_exceptions` in `profile.config.json` are skipped and cost no requests. Only repos where a bot commits straight to main belong there: this one (the README refresh) and `iBetaBot` (the state of the bot).
- **The alert:** one issue titled `Branch protection drift`, opened, updated in place and closed like the fleet watchdog issue. Unreadable repos never close it, and a low API budget (under 250 core requests left) skips the scan.
- **The tile:** `img/security.svg` shows how many of the expected repos enforce required checks. It comes from the README build: a repo that enforces them is asked once per UTC day (cached), any other repo on every refresh, so newly required checks show up with the next refresh. The tile is left out until every repo answered.
- **Dry run:** `GITHUB_TOKEN=$(gh auth token) python scripts/protection_drift.py --dry-run`.
