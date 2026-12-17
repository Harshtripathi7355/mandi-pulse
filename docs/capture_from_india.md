# Capturing from India

## Why

data.gov.in does not answer connections from outside India. On 2026-12-13 we ran the
`net-probe` workflow from a GitHub-hosted runner (AWS us-west-2, Oregon) and got:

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
the code work. The capture just has to run from an Indian IP address.

Everything downstream (load, entity resolution, dbt, app) runs anywhere, because it reads the
captures from the `raw-snapshots` branch.

## Option A: a Windows laptop in India (in use since 2026-12-13)

### What is installed

| Item | Where / how |
|---|---|
| Repository | `D:\Harsh Tripathi\Mandi Price Intelligence\mandi-pulse` |
| Python env | `.venv` in the repo, created with `py -3.12 -m venv .venv`, then `.venv\Scripts\python.exe -m pip install -e ".[dev,dbt,app]"` |
| API key | `.env` in the repo (`DATA_GOV_IN_API_KEY=...`), copied from `.env.example`. Never commit it. |
| git push | Works through Git Credential Manager under the logged-in Windows user |
| Scheduled entry point | `scripts\capture.cmd` |
| Log | `data\capture.log` (appended on every run) |
| Raw captures | `data\raw`, a clone of branch `raw-snapshots` |

`scripts\capture.cmd` is a batch file with CRLF line endings. It:
1. changes to the repository folder;
2. uses `.venv\Scripts\python.exe` if it exists, or else `python` from PATH;
3. sets `PYTHONIOENCODING=utf-8`;
4. appends a `==== date time` header and all output to `data\capture.log`;
5. runs `scripts\capture_push.py`.

`scripts\capture_push.py` then does the following:
1. clones branch `raw-snapshots` into `data\raw` on the first run, and runs `git pull --rebase`
   on later runs;
2. captures today's (IST) prices into `data\raw`;
3. commits everything in `data\raw` and pushes it to `raw-snapshots`.

A `.gitignore` in `data\raw` keeps half-written partitions (`.tmp-*/`) and backups (`*.old/`)
out of the commit. A later run on the same day overwrites that day's partition. An empty API
response never overwrites an existing partition.

The first real capture from this laptop ran at 21:33 IST on 2026-12-13. It wrote 9,014 rows and
pushed them.

### When to run: 12:47 and 22:13 IST

On 2026-12-13, data.gov.in's daily dataset showed "last updated" at 21:30 IST. That makes the
**22:13** run the one that matters: it captures the day's full update. The **12:47** run is a
safety net. If the laptop is off in the evening, it still leaves a partial snapshot of the day.

### One-time setup (already done on this laptop)

```powershell
cd "D:\Harsh Tripathi\Mandi Price Intelligence\mandi-pulse"
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev,dbt,app]"
copy .env.example .env        # then put the key after DATA_GOV_IN_API_KEY=
scripts\capture.cmd           # manual test run
Get-Content data\capture.log -Tail 20   # expect status=success and "pushed to raw-snapshots"
```

### Register the scheduled task

Run this in a normal (non-admin) PowerShell window as the user who owns the git credentials. It
creates **one task with two daily triggers**:

```powershell
$repo = "D:\Harsh Tripathi\Mandi Price Intelligence\mandi-pulse"
$action = New-ScheduledTaskAction -Execute "cmd.exe" `
    -Argument "/c `"$repo\scripts\capture.cmd`"" -WorkingDirectory $repo
$triggers = @(
    New-ScheduledTaskTrigger -Daily -At "12:47"
    New-ScheduledTaskTrigger -Daily -At "22:13"
)
$settings = New-ScheduledTaskSettingsSet `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 1) `
    -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName "mandi-pulse capture" `
    -Description "Capture data.gov.in mandi prices and push to raw-snapshots (docs/capture_from_india.md)" `
    -Action $action -Trigger $triggers -Settings $settings
```

What the settings do:
- `-StartWhenAvailable` is "Run task as soon as possible after a scheduled start is missed".
  If the laptop was off or asleep at 12:47 or 22:13, the task runs shortly after the next boot
  or wake. A late run is fine: the script always captures *today* in IST.
- `-AllowStartIfOnBatteries` and `-DontStopIfGoingOnBatteries` let the task start on battery
  and keep running if the charger is unplugged. The defaults for both are the opposite, and
  `schtasks /Create` cannot change them, so use `Register-ScheduledTask`.
- `-ExecutionTimeLimit 1h` stops a hung run. A normal run takes about a minute.
- `-MultipleInstances IgnoreNew` skips a trigger if the previous run is still going.
- No `-User` or `-Principal` is given, so the task runs as you and **only while you are logged
  on**. This matters because `git push` uses your Git Credential Manager login, which a task
  running "whether user is logged on or not" without a stored password (S4U) cannot use. A
  console window flashes briefly on each run.
- `-At` is read in the laptop's time zone (IST) when the task is registered. 12:47 and 22:13
  IST are stored as 07:17 and 16:43 UTC.
- The script path contains spaces, so it is passed quoted to `cmd.exe /c`.

**Waking from sleep (optional, not relied on).** You can add `-WakeToRun` to
`New-ScheduledTaskSettingsSet`. It works only if:
- the laptop is asleep, not shut down or hibernated;
- "Allow wake timers" is enabled in Power Options > Advanced settings > Sleep, for battery and
  plugged in;
- the hardware honours wake timers. Many modern-standby laptops ignore them on battery.

Waking a laptop in a closed bag is also undesirable. In practice, `-StartWhenAvailable` is the
safety net: the capture runs the next time the laptop is on.

### Check, run, disable, delete

```powershell
# Status: last run time, last result (0 = success), next run time
Get-ScheduledTask -TaskName "mandi-pulse capture" | Get-ScheduledTaskInfo

# Run once now (output goes to data\capture.log)
Start-ScheduledTask -TaskName "mandi-pulse capture"

# Pause and resume
Disable-ScheduledTask -TaskName "mandi-pulse capture"
Enable-ScheduledTask  -TaskName "mandi-pulse capture"

# Remove
Unregister-ScheduledTask -TaskName "mandi-pulse capture" -Confirm:$false

# Remove the older two-task setup created with schtasks, if it exists
schtasks /Delete /TN "mandi-pulse capture 1" /F
schtasks /Delete /TN "mandi-pulse capture 2" /F
```

### Last result codes

`LastTaskResult` is the exit code of `cmd.exe`, so it reports how the run ended, not whether the
capture wrote rows. Always read `data\capture.log` as well: it ends each successful run with
`status=success rows=... pages=...` followed by `pushed to raw-snapshots`.

| Value | Hex | Means |
|---|---|---|
| 0 | `0x0` | Ran to the end |
| 3221225786 | `0xC000013A` | Terminated (Ctrl+C, the console window closed, logging off during a run) |
| 267009 | `0x41301` | Still running |
| 267011 | `0x41303` | Has not run yet since it was registered |

A terminated or failed run needs no repair. The capture always fetches *today* in IST and
rewrites that day's file, so the next scheduled run, or `Start-ScheduledTask`, catches up and the
day ends up complete. Only a day that no run ever covered needs
`python -m ingestion.backfill_historical run --start <day> --end <day> --raw-dir data\raw`.

Read the log:

```powershell
$repo = "D:\Harsh Tripathi\Mandi Price Intelligence\mandi-pulse"
Get-Content "$repo\data\capture.log" -Tail 40          # last runs
Get-Content "$repo\data\capture.log" -Tail 5 -Wait     # follow a run live (Ctrl+C to stop)
Select-String -Path "$repo\data\capture.log" -Pattern "^====|pushed|status=|Error" | Select-Object -Last 20
```

Each run starts with a `==== <date> <time>` line. A good run prints the snapshot status and then
`pushed to raw-snapshots`. If nothing changed since the previous run, it prints
`No change in snapshot.` instead. `LastTaskResult` in `Get-ScheduledTaskInfo` is the exit code
of `capture.cmd`.

### Days the laptop is off all day

The daily resource serves only the current day, so a day with no run at all is lost from the
daily captures. It can be refilled later from the historical (variety-wise) resource, which is
kept current to within a few days:

```powershell
cd "D:\Harsh Tripathi\Mandi Price Intelligence\mandi-pulse"
$env:PYTHONIOENCODING = "utf-8"
.venv\Scripts\python.exe -m ingestion.backfill_historical run --start 2026-12-20 --end 2026-12-20
```

Things to know about the backfill:
- It writes to `data\raw` under the source `backfill_variety`, kept apart from the daily
  `agmarknet` captures.
- By default it covers only the backfill commodity list (`DEFAULT_COMMODITIES` in
  `ingestion/backfill_historical.py`). Pass `--commodities ...` to widen it.
- It does not push. The next scheduled capture commits and pushes everything in `data\raw`,
  backfill included. To push right away instead:
  `git -C data\raw add -A; git -C data\raw commit -m "backfill 2026-12-20"; git -C data\raw push origin raw-snapshots`.

On Linux or macOS, run `make capture` from cron instead.

## Option B: a small cloud VM in an Indian region (not verified)

For example, a free-tier VM in AWS ap-south-1 (Mumbai) or in Oracle Cloud's Mumbai or Hyderabad
regions. **None of this has been tested.** First run the `net-probe` steps there, or
`curl -I https://api.data.gov.in/`, because some services also block cloud address ranges.

There are two ways to use the VM:
- Run `make capture` from cron on the VM.
- Register the VM as a GitHub self-hosted runner (repo Settings > Actions > Runners > New
  self-hosted runner). Then set the repository variable `MANDI_RUNNER` to `self-hosted`
  (Settings > Secrets and variables > Actions > Variables). The `daily-snapshot`, `api-recon`
  and `backfill` workflows then run on the VM, using the repository secret, with no other
  changes.

Until `MANDI_RUNNER` is set, the scheduled `daily-snapshot` runs are skipped instead of failing
every day.
