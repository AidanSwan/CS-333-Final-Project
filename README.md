# Tally

Tally is a command line budget and expense tracker. Import the CSV export from your
bank, sort each transaction into a spending category with keyword rules, and see
where the money went each month compared to your budget.

CS 333 Testing and DevOps final project (Aidan Swan).

## Install

Install from a clone of this repository (Python 3.11 or newer):

```bash
git clone https://github.com/AidanSwan/CS-333-Final-Project.git
cd CS-333-Final-Project
pip install .
```

Or download the wheel (`.whl`) from the latest
[release](https://github.com/AidanSwan/CS-333-Final-Project/releases/latest) and run
`pip install tally_budget-<version>-py3-none-any.whl`.

## Usage

Run from the repository root to try it on the sample exports in `tests/fixtures/`:

```bash
tally import tests/fixtures/chase_november.csv --bank chase
tally rules add starbucks Dining
tally rules add "whole foods" Groceries
tally rules list
tally categorize
tally budget set Dining 200
tally report --month 2026-11
tally export --month 2026-11 -o november-report.csv
```

* Data is stored in SQLite at `~/.tally/tally.db`. Use `--db PATH` or the `TALLY_DB`
  environment variable to use another file.
* Amounts are signed: purchases are negative, credits and refunds are positive.
  Refunds reduce the spending of their category.
* Importing the same transaction twice (same date, amount and description) is ignored,
  so overlapping exports are safe to import.
* Rules match case insensitively anywhere in the description; the first matching rule
  wins. Transactions with no match are put in `Uncategorized` and are tried again the
  next time you run `tally categorize`.

### Supported bank layouts

| `--bank`     | Date column        | Description   | Amount                                  |
|--------------|--------------------|---------------|-----------------------------------------|
| `chase`      | `Posting Date`     | `Description` | `Amount` (signed)                       |
| `capitalone` | `Transaction Date` | `Description` | `Debit` / `Credit` (unsigned)           |
| `discover`   | `Trans. Date`      | `Description` | `Amount` (purchases positive, flipped)  |
| `generic`    | `Date`             | `Description` | `Amount` (signed)                       |

### Sample report: `november.csv`

`november.csv` in the repository root is an example of what `tally export` writes: the
November 2026 report, one row per category.

| Column      | Meaning                                                            |
|-------------|--------------------------------------------------------------------|
| `category`  | Spending category (`Uncategorized` when no rule matched)           |
| `spent`     | Total spent in the category that month                             |
| `budget`    | Limit set with `tally budget set`; empty if none                   |
| `remaining` | `budget` minus `spent`; empty if there is no budget                |
| `status`    | `ok`, `over budget`, or `unbudgeted` when no budget is set         |

It is a report, not a bank export, so it can't be passed to `tally import`. It is the
only CSV committed outside `tests/fixtures/`; `.gitignore` excludes all other `*.csv`
exports.

## Development

Activate the virtual environment with `source .venv/bin/activate` on macOS and Linux, or
`.venv\Scripts\activate` on Windows.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

ruff check .
coverage run -m unittest discover -s tests
coverage report
coverage html
python -m build
```

```
src/tally/
  parsers.py      bank CSV -> Transaction (dates, exact Decimal amounts, sign rules)
  categorizer.py  keyword rules -> category
  budget.py       spending per category vs. limits
  report.py       monthly report, text and CSV output
  storage.py      SQLite persistence (connection injected; in-memory in tests)
  cli.py          argparse front end; main(argv, out, err) returns an exit code
tests/
  unit/           one test module per source module, mocks where a unit doesn't own a dependency
  integration/    real modules + tests/fixtures CSVs + a real SQLite file, no mocks
```

## CI/CD

* **`.github/workflows/ci.yml`** runs on every push and pull request on Python 3.11,
  3.12 and 3.13: Ruff, all tests under branch coverage (fails below 75%), `python -m build`,
  and uploads the HTML coverage report as an artifact.
* **`.github/workflows/release.yml`** runs when a `v*` tag is pushed: re-runs CI, checks
  the tag matches the `pyproject.toml` version, builds the sdist and wheel, and creates a
  GitHub Release with generated notes and the sdist and wheel attached.
  When the `PUBLISH_TO_PYPI` repository variable is `true`, it also publishes to TestPyPI,
  installs from TestPyPI and runs `tally --version`, then publishes to PyPI.

### Releasing

```bash
git switch main
git pull
git tag v0.1.0
git push origin v0.1.0
```

The tag must match `version` in `pyproject.toml`. Each release is listed on the
repository's Releases page, where the wheel can be downloaded and installed with
`pip install tally_budget-<version>-py3-none-any.whl`.

### Optional PyPI publishing setup

1. On both [PyPI](https://pypi.org/manage/account/publishing/) and
   [TestPyPI](https://test.pypi.org/manage/account/publishing/), add a *pending trusted
   publisher* for project `tally-budget`, this repository, workflow `release.yml`, and
   environment `pypi` / `testpypi` respectively.
2. In the GitHub repository settings, create the `testpypi` and `pypi` environments.
3. Under Settings → Secrets and variables → Actions → Variables, add `PUBLISH_TO_PYPI`
   with the value `true`.