# Capturing from India

## Why

data.gov.in does not answer connections from outside India. Measured on 2026-12-13 with
the `net-probe` workflow from a GitHub-hosted runner (AWS us-west-2, Oregon):

| URL | Result |
|---|---|
| https://api.data.gov.in/ (164.100.61.198) | connection refused (curl exit 7) |
| http://api.data.gov.in/ | connection refused (curl exit 7) |
| https://data.gov.in/ (164.100.61.218) | connection refused (curl exit 7) |
| https://www.data.gov.in/ (CDN) | HTTP 503 |
| https://agmarknet.gov.in/ | HTTP 403 |
| https://enam.gov.in/ | HTTP 200 |

The `daily-snapshot` and `api-recon` runs failed the same way (`httpx.ConnectError:
[Errno 111] Connection refused`), and so did a cloud sandbox outside India. The API key and
code are fine; the capture has to run from an Indian IP address.

Everything downstream (load, entity resolution, dbt, app) runs anywhere: it reads the
captures from the `raw-snapshots` branch.

## Option A: a laptop or desktop in India (Windows)

One-time setup, in PowerShell from the repository folder:

```powershell
git clone https://github.com/Harshtripathi7355/mandi-pulse.git
cd mandi-pulse
python -m pip install -e .
copy .env.example .env      # then put the key after DATA_GOV_IN_API_KEY=
python scripts\capture_push.py   # first run: should print status=success and "pushed"
```

`git push` must work from this machine (GitHub login through Git Credential Manager).

Schedule it twice a day (12:47 and 22:13; the later run overwrites the day's partition):

```powershell
$cmd = Join-Path (Get-Location).Path "scripts\capture.cmd"
schtasks /Create /TN "mandi-pulse capture 1" /SC DAILY /ST 12:47 /TR "`"$cmd`""
schtasks /Create /TN "mandi-pulse capture 2" /SC DAILY /ST 22:13 /TR "`"$cmd`""
```

`scripts\capture.cmd` appends its output to `data\capture.log`.

In Task Scheduler, tick "Run task as soon as possible after a scheduled start is missed"
for both tasks so a capture still happens when the laptop was off at that time. A day on
which the machine is never on is a gap: the API serves only the current window.

On Linux or macOS the same works with `make capture` from cron.

## Option B: a small cloud VM in an Indian region

For example a free-tier VM in AWS ap-south-1 (Mumbai) or Oracle Cloud's Mumbai/Hyderabad
regions. Not yet verified: run the `net-probe` steps there (or `curl -I
https://api.data.gov.in/`) first, since some services also block cloud address ranges.

Either run `make capture` from cron on the VM, or register the VM as a GitHub self-hosted
runner (repo Settings > Actions > Runners > New self-hosted runner) and set the repository
variable `MANDI_RUNNER` to `self-hosted` (Settings > Secrets and variables > Actions >
Variables). The `daily-snapshot`, `api-recon` and `backfill` workflows then run on the VM
with the repository secret, unchanged. Until `MANDI_RUNNER` is set, the scheduled
`daily-snapshot` runs are skipped instead of failing every day.
