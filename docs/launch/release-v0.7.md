# Free-Research-Crew v0.7

The first paper on an open question, a harder gate guard and fixes from an audit of the crew
tool (plugin version 0.2.1, protocol 0.2), and the scoreboard and skill catalog now online.

- [Crew scoreboard](https://brycewang-stanford.github.io/Free-Research-Crew/site/scoreboard.html)
- [Skill catalog](https://brycewang-stanford.github.io/Free-Research-Crew/site/)

## Install or update

```bash
# new install
claude plugin marketplace add brycewang-stanford/Free-Research-Crew
claude plugin install crew@free-research-crew

# update an existing install, then restart Claude Code
claude plugin marketplace update free-research-crew
claude plugin update crew@free-research-crew

# Codex, from a clone: pull, rerun the installer, then trust the crew guard in /hooks
python3 crew/adapters/codex/install.py
```

Then run `/crew:start` in an empty folder. How it works:
[`crew/README.md`](https://github.com/brycewang-stanford/Free-Research-Crew/blob/main/crew/README.md).

## Ninth gallery paper: an open question

[California's $20 fast-food minimum wage](https://github.com/brycewang-stanford/Free-Research-Crew/tree/main/gallery/ss-ca-fastfood-wage)
is the first paper with no seed and no answer key. It is pre-specified but not blind: the
published estimates were known before the design was fixed.

- **Employment:** −0.030 log points, 95% interval [−0.106, 0.047]. The pre-specified label is
  **inconclusive**, qualified because non-fast-food employment also moved (the placebo
  failed).
- **Precision:** a power run made before any post-period data were read showed that the
  design could not separate the two published readings.
- **First stage:** the weekly-earnings effect (t = 2.66) is not supported at the
  pre-specified critical value, which one comparison state's data break sets. Two checks
  added after the results point in opposite directions.
- **Process:** 20 review rounds; clean rerun 28/28. Two report-only analysis runs were made
  without a passing code review, with the author's consent, and the paper says so.

## Crew 0.2.1

**Gate guard**

- Refuses the hidden answer keys under any letter case or shell-glob spelling, including a
  subagent's search over a tree that holds them.
- Reads the gate from the command's arguments, and withholds approval when the reply
  negates it or asks to wait.

**Workspace tool**

- `process.tex` collects Reviewer models and independence from every review.
- A missing program or bad metrics JSON is recorded as a failed run instead of a traceback.
- Usage measurement no longer counts unrelated or late subagents; `gallery/usage.json` was
  re-measured.
- `crew.py next` waits for open writing and figure tasks before suggesting the paper review;
  `crew.py changes` skips fetched raw data.

**Stricter than 0.2.0** (a command that worked before may now be refused)

- An analysis run must name the script it executes with `--code`.
- `init --seed` requires an existing seed on the matching track.
- A gate cannot be requested if it is already approved or an earlier gate is not.
- More temporary-directory paths are refused.

The protocol is unchanged (0.2), and all nine gallery papers still pass the protocol check.

## The gallery so far

Nine papers are final, each with all four human gates and a passing clean rerun. Across
them: 118 review rounds; 8 critical, 141 major and 345 minor distinct findings; no gate
approved over an open critical finding. Five of the six answer keys pass;
`ss-card-proximity` stays a fail because its seed did not name the column the key checks.
The technical-report draft, cover posters and launch video now cover all nine.

## Also

- The repository safety scan is about six times faster, README star counts refresh
  themselves, and the unit tests also run on Python 3.9.

## Known limits

- None of the 118 reviews was cross-family; the Reviewer ran on the same model family as
  the authors.
- No paper has yet passed all four gates in Codex.
- The gate guard narrows agents to the honest path, but it is not a sandbox.
- The papers are demonstrations and are not submitted anywhere.

The Reviewer's design follows [ARIS](https://github.com/wanshuiyin/Auto-claude-code-research-in-sleep). CC0.
