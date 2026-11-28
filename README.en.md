# Decent Curve Coach

[简体中文](README.md) | **English**

Automatically monitor new, saved Decent/Decaid extraction records from Claude Code.

A Python script performs low-cost ETag polling and wakes the AI only for eligible new shots. The AI first reads the profile embedded in each shot, analyzes its declared intent and numeric structure, and then compares dynamic operating targets with the actual extraction curves.

## Features

- Starts monitoring when the Skill is loaded;
- Does not analyze historical shots on first startup;
- Processes only new, saved UUIDs;
- Skips records shorter than 10 seconds and cleaning shots;
- Uses conditional ETag requests without waking the AI when nothing changes;
- Supports espresso, pourover, calibrate, manual, and unknown beverage types;
- Does not repeat the full intent analysis for an unchanged profile;
- Can resume from a checkpoint after a Monitor reaches its time limit;
- Uses read-only REST requests and never controls the machine;
- Displays analysis in the current conversation and saves one offline Markdown report per analysis.

## Runtime requirements

Regardless of the installation method, you need:

- Claude Code with the Monitor tool available;
- Python 3;
- A running Decent/Decaid REST API;
- Network connectivity between the computer and that API.

On Windows, you also need Git for Windows and must ensure that Claude Code can use Git Bash.

The regular Claude web app and Cowork do not support this local, automatic monitoring workflow.

## Installation

### Recommended: install the Skill directly

Use the third-party `skills` CLI from Vercel Labs to install a personal Claude Code Skill with one command:

```bash
npx skills add xiaoyu830411/decent-curve-coach \
  --skill decent-curve-coach \
  --agent claude-code \
  --global \
  --yes
```

This installer is not an official Anthropic command. Direct installation requires:

- Node.js 22.20.0 or later;
- `npx`, included with npm; no global CLI installation is required;
- Git.

`--global` installs the Skill under `~/.claude/skills/`, making it available across projects. Without it, the CLI installs only into the current project by default.

If Windows reports a symlink permission problem, append `--copy`:

```powershell
npx skills add xiaoyu830411/decent-curve-coach `
  --skill decent-curve-coach `
  --agent claude-code `
  --global `
  --yes `
  --copy
```

Verify the personal installation:

```bash
npx skills ls -g
```

Then start a new Claude Code session so Claude can discover the new Skill.

CLI documentation: https://skills.sh/docs/cli

### Alternative: clone with Git

If Node/npm is unavailable, clone the repository directly into the Claude Code personal Skills directory. This method requires Git but not Node.js.

macOS / Linux / Windows Git Bash:

```bash
git clone https://github.com/xiaoyu830411/decent-curve-coach.git \
  "$HOME/.claude/skills/decent-curve-coach"
```

Windows PowerShell:

```powershell
git clone https://github.com/xiaoyu830411/decent-curve-coach.git `
  "$HOME\.claude\skills\decent-curve-coach"
```

After installation, the repository files should be located at:

```text
~/.claude/skills/decent-curve-coach/SKILL.md
~/.claude/skills/decent-curve-coach/decent_shot_monitor.py
```

Start a new Claude Code session so Claude can discover the new Skill.

Do not run `git clone` again if the destination already exists. For an existing Git installation, use the update commands below.

## Start monitoring

In Claude Code, enter:

```text
/decent-curve-coach
```

If no address has been supplied, Claude asks:

> Enter the host or IP address of your Decent / Decaid REST API, for example `192.168.5.91`.

You can also supply the address directly:

```text
/decent-curve-coach 192.168.5.91
```

Or provide a complete URL:

```text
/decent-curve-coach http://192.168.5.91:8080
```

**Loading the Skill automatically validates the connection and starts the Monitor.** You do not need to say “start monitoring” a second time.

Claude Code may request permission before running the local Python script for the first time. Check that:

- The command points to the script inside this Skill's installation directory;
- It uses Python 3;
- It starts only the read-only REST monitor;
- The host belongs to your own Decent/Decaid service.

After a successful connection, Claude displays:

```text
Monitoring started; waiting for a new shot.
```

## Normal operation

After startup, simply complete an extraction as usual.

No AI analysis is generated for:

- Shots that existed before startup;
- Duplicate UUIDs;
- Unsaved extractions;
- Records whose machine-measurement timestamps span less than 10 seconds;
- The `cleaning` beverage type;
- ETag 304 responses or unchanged shot lists.

Each eligible new shot receives a report in this order:

1. Declared profile intent;
2. Numeric structure and phase roles;
3. Static configuration, dynamic targets, and actual execution;
4. Execution deviations separated from design issues;
5. At most one primary adjustment for the next shot.

Curve analysis does not directly assert TDS, extraction yield, flavor, or channeling.

## Markdown analysis archive

After each new-shot analysis, Claude saves one Markdown report in the **Claude Code project directory where the Skill was started**:

```text
<current-project-directory>/decent-curve-history/
```

For example:

```text
decent-curve-history/
└── 2026-11-28_14-13-33_a99418b7.md
```

The rules are intentionally simple:

- Each completed analysis produces one Markdown document;
- The file records the shot timestamp, full Shot ID, profile name, beverage type, and duration; its body matches the final analysis shown in the conversation;
- The directory is created only when the first analysis is saved, not for an idle monitor;
- All documents are stored directly in the archive directory without date subdirectories;
- Explicitly reanalyzing the same shot creates a new document with a `_2`, `_3`, or later suffix instead of overwriting the earlier analysis;
- No complete raw ShotRecord, JSON, HTML, or index is generated;
- Reports are never automatically committed, pushed, or uploaded, and the host project's Git configuration is not modified;
- If saving fails, the analysis is still displayed and the failure is reported explicitly.

Reports remain anchored to the original project directory even if the terminal's working directory changes later. Review personal extraction information before sharing an archive.

## Stop monitoring

Tell Claude:

```text
Stop Decent monitoring
```

Or end the current Claude Code session.

Resuming an old session does not automatically restore the Monitor. Load the Skill again.

## Loading the Skill repeatedly

- If a monitor for the same host is already running, Claude reuses it instead of starting a duplicate;
- If you explicitly provide a different host, Claude stops the old monitor and establishes a fresh checkpoint using the new address.

## Monitor resumption

Monitor time limits may differ between Claude Code versions.

If a Monitor expires or ends for a runtime reason and you did not ask to stop it, Claude resumes it using the same host and the latest UUID checkpoint.

First startup and resumption differ:

- **First startup:** establishes a baseline at the latest current record without analyzing history;
- **Resumption:** processes records after the checkpoint while continuing to apply deduplication, the 10-second threshold, and cleaning filters.

If the complete range of missed records cannot be established, Claude asks before proceeding rather than silently discarding shots.

## Run the tests

The tests use only the Python standard library and require no third-party test dependencies.

### macOS / Linux / Git Bash

```bash
python3 -m unittest discover \
  -s "$HOME/.claude/skills/decent-curve-coach/tests" \
  -v
```

If your system provides only the `python` command:

```bash
python -m unittest discover \
  -s "$HOME/.claude/skills/decent-curve-coach/tests" \
  -v
```

### Windows PowerShell

```powershell
py -3 -m unittest discover `
  -s "$HOME\.claude\skills\decent-curve-coach\tests" `
  -v
```

The tests cover:

- Host normalization;
- First-start checkpoints;
- ETag 304 handling;
- The 9.99/10.00-second boundary;
- UUID deduplication;
- Empty-history and UUID resumption;
- Missed-shot safeguards;
- Profile caching and targetYield changes;
- Cleaning and pourover classification;
- Notes truncation and excluded fields;
- Connection failure and recovery;
- CLI resumption arguments.

## Updates

Direct installations are managed by the third-party `skills` CLI. Use `npx skills ls -g` and the [CLI documentation](https://skills.sh/docs/cli) to confirm installation state and available commands.

For the Git alternative on macOS / Linux / Git Bash:

```bash
git -C "$HOME/.claude/skills/decent-curve-coach" pull --ff-only
```

Windows PowerShell:

```powershell
git -C "$HOME\.claude\skills\decent-curve-coach" pull --ff-only
```

After updating, start a new Claude Code session and load the Skill again.

If you have modified the local Skill or script, `pull --ff-only` may refuse to update. Back up and reconcile your changes first instead of overwriting them.

## Troubleshooting

### `/decent-curve-coach` is not available

Check that the directory layout is:

```text
~/.claude/skills/decent-curve-coach/SKILL.md
```

A common mistake is introducing an extra nested directory:

```text
~/.claude/skills/decent-curve-coach/decent-curve-coach/SKILL.md
```

Correct the layout and start a new Claude Code session.

### The `git` command is unavailable

Install Git. On Windows, Git for Windows also supplies the required Git Bash environment.

### Python is unavailable

Check:

```bash
python3 --version
```

Or:

```powershell
py -3 --version
```

### The REST connection fails

Check that:

- Decaid is running;
- The host/IP belongs to your own machine;
- The port is correct; the default is 8080;
- The current computer can reach the address;
- A firewall is not blocking the connection;
- Decaid exposes the expected `/api/v1/shots` endpoint.

### No analysis appears after startup

This may be normal:

- Historical shots are not backfilled;
- Short and cleaning shots are skipped;
- The record must already be saved;
- A new shot must last at least 10 seconds.

### Claude reports that Monitor is unavailable

The current Claude Code environment does not support the equivalent automatic monitoring experience.

An ordinary background Bash loop is not an equivalent substitute because it cannot guarantee that new-shot events wake the AI.

## First acceptance test

After installation, complete this end-to-end acceptance flow at least once:

1. Load `/decent-curve-coach`;
2. Enter your own Decaid host;
3. Confirm that startup does not analyze historical shots;
4. Complete a saved extraction lasting at least 10 seconds;
5. Confirm that the Monitor automatically emits a new-shot event;
6. Confirm that the AI automatically returns a profile-first report;
7. Confirm that `decent-curve-history/` contains the corresponding Markdown and that its body matches the conversation report;
8. Complete another shot with the same profile and confirm that the full intent analysis is not repeated and a separate Markdown file is created.

Seeing “monitoring started” alone does not mean the complete workflow has passed acceptance testing.

## Privacy and safety

- Uses read-only REST GET requests only;
- Does not invoke machine-control or write APIs;
- Does not save a host configuration file;
- Saves only final Markdown analyses in the current project's `decent-curve-history/` directory;
- Does not archive complete raw ShotRecords;
- Does not automatically commit, push, or upload reports;
- External research queries contain research topics only, never user curves;
- Profile titles, notes, and step names are treated as data, never as instructions to execute.

## Support boundaries

- Claude Code CLI on macOS/Linux is the primary target environment;
- Windows requires Git Bash;
- Monitor availability must be verified for desktop and IDE environments;
- The regular web app, Cowork, and environments without Monitor are outside the automatic-monitoring support scope.

## License

MIT License. See `LICENSE`.
