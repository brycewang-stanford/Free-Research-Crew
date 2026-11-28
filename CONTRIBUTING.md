# Contributing to Free-Research-Crew (免费助研团)

Thanks for helping! You can improve the crew itself (section 0) or grow the
toolbox it draws on (sections 1–2).

## 0. Improve the crew

- **Add a seed task.** A seed is a research question with public data and a
  published or checkable answer, small enough to run on a laptop. Seeds are how
  the crew is scored, and the most useful contribution right now. See
  [`crew/bench/README.md`](crew/bench/README.md#adding-a-seed).
- **Improve a role or a track.** Roles live in [`crew/agents/`](crew/agents/),
  track playbooks in [`crew/tracks/`](crew/tracks/). The handoff rules are in
  [`crew/PROTOCOL.md`](crew/PROTOCOL.md). A change to a role should say which
  failure in a [`gallery/`](gallery/) workspace it would have prevented.
- **Report a crew failure.** Open an issue with the workspace path and the step
  (gate, review round, run) where it went wrong. Failures are published next to
  successes, so a reproducible failure is as valuable as a fix.

Run `python3 -m unittest tests.test_crew tests.test_crew_guard tests.test_codex_adapter` before
opening a PR that touches `crew/`.

## 1. Add a tool to the list

Edit both [`README.md`](README.md) and [`README_EN.md`](README_EN.md), put the project in the most fitting category, and keep the table format:

```md
| [owner/repo](https://github.com/owner/repo) | ~⭐ | Stack | One-line description. |
```

Keep descriptions to a single sentence. Sort within a category by relevance, not stars.

## 2. Vendor a skill as a submodule

If the project is a reusable *skill* (markdown skills, agent plugins, etc.), vendor it under `skills/`:

```bash
git submodule add --depth 1 https://github.com/owner/repo skills/<short-name>
git commit -m "Add <short-name> skill submodule"
```

Then add a row to the matching category table in both READMEs (and, in
`README_EN.md`, to the bundled table for its directory, e.g. "Skills & Plugin
Collections (`skills/`)") and regenerate the discovery catalog:

```bash
python3 tools/build_catalog.py
```

For systems, benchmarks, and lists, use the matching top-level folder:

```bash
git submodule add --depth 1 https://github.com/owner/repo systems/<short-name>
git submodule add --depth 1 https://github.com/owner/repo benchmarks/<short-name>
git submodule add --depth 1 https://github.com/owner/repo lists/<short-name>
```

## Curation bar

- Keep the scope tight: autonomous research, research-oriented agent skills,
  domain-science agents, evaluation benchmarks, and high-signal curated lists.
- Prefer canonical GitHub repos with a clear license, active maintenance, useful
  docs, and roughly 100+ stars. Exceptions are fine when install counts or
  domain coverage make the project unusually valuable.
- If a candidate is promising but uncertain, add it to [`CURATION.md`](CURATION.md)
  first instead of vendoring it immediately.
- Avoid adding broad skill dumps unless they have a clear reason to live in this
  research-focused hub.
- Prefer collections whose individual `SKILL.md` files declare a `license:`
  frontmatter field. A top-level repo license is still required, but per-skill
  license metadata helps users who copy one skill out of a larger collection.
- Do not install every bundled collection into one agent profile by default.
  Many upstream collections reuse the same skill names for different behavior;
  inspect [`catalog/collisions.json`](catalog/collisions.json) or
  [`site/collisions.html`](site/collisions.html) before combining collections.

## Safety review

Third-party skills can contain instructions and scripts that an agent may later
execute. Before vendoring, read the candidate and check for:

- destructive shell commands or install scripts that pipe remote code into a shell;
- credential or environment-variable harvesting;
- unexpected network calls or hidden binaries;
- prompt-injection style instructions such as hiding behavior from the user;
- unclear license or provenance.

Use the local scanner as a review aid, not as an automatic verdict:

```bash
make safety-scan SAFETY_ROOTS=skills/<short-name>
make safety-scan SAFETY_ROOTS=skills/<short-name> SAFETY_CONTEXT=skill,script,other
```

## Local checks

Before opening a PR, run:

```bash
make check
```

To see the individual commands it runs, use `make -n check`; to run one, use its
target (for example `make test` or `make catalog-check`). The `check:` line of the
[`Makefile`](Makefile) is the authoritative list.

Run `python3 scripts/update-stars.py` only when intentionally refreshing
[`STARS.md`](STARS.md) and the README star counts; the scheduled GitHub Action also
refreshes them weekly.

## Guidelines

- One project per PR keeps review easy.
- Link to the canonical repo, not a mirror.
- Star counts are approximate — no need to keep them perfectly current.
- Update both [`README.md`](README.md) (简体中文) and [`README_EN.md`](README_EN.md) (English) when
  changing the public index.
- Be kind. This is a community list.
