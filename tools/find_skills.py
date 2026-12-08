#!/usr/bin/env python3
"""Search the bundled skills from the terminal, and optionally install the hits.

Reads ``catalog/search-index.json`` (committed, so searching works without the
submodules checked out) and ranks skills by how well their name, facet tags and
trigger description match the query. Duplicates (the same skill rebundled in
another collection) and templates are hidden unless ``--all`` is given.

    python3 tools/find_skills.py difference in differences
    python3 tools/find_skills.py "literature review" --tag paper-search --limit 5
    python3 tools/find_skills.py rebuttal --collection empirical-research-skills --json
    python3 tools/find_skills.py "regression discontinuity" --limit 2 --install ~/.claude/skills --dry-run
    python3 tools/find_skills.py --path skills/aris/skills/auto-review-loop/SKILL.md --install ~/.claude/skills

``--path`` picks skills by their exact catalogue path (repeatable), duplicates and
templates included; the search site's "Install" box gives this command.

``--install DEST`` copies each listed skill's directory into DEST (it needs the
submodules: run ./setup.sh first). It refuses to overwrite without ``--force``,
refuses two hits with the same name, never copies a collection-root skill (whose
"directory" is a whole repository), and skips any skill whose own files carry a
high or critical safety finding (the starter kits' gate) unless
``--allow-flagged``. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX_PATH = ROOT / "catalog" / "search-index.json"

_WORD_RE = re.compile(r"[a-z0-9]+")
# A skill name becomes a directory name under DEST; names come from third-party frontmatter.
SAFE_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]*")
STOPWORDS = frozenset(
    "a an and for in of on or the to with use using skill skills how what when which".split()
)


def words(text: str) -> list[str]:
    return _WORD_RE.findall(text.lower())


def query_terms(query: str) -> list[str]:
    terms = [w for w in words(query) if w not in STOPWORDS]
    return terms or words(query)


def term_in(term: str, vocabulary: set[str]) -> bool:
    """A query term matches a word it equals, or one it is a stem of ("regress" ~ "regression").
    Stems need four letters, so "did" does not match "didn't"-like fragments."""
    if term in vocabulary:
        return True
    return len(term) >= 4 and any(word.startswith(term) for word in vocabulary)


@dataclass
class Hit:
    score: float
    skill: dict


def score_skill(skill: dict, terms: list[str], phrase: str) -> float:
    name = skill.get("name", "")
    name_words = set(words(name))
    tags = skill.get("tags") or []
    tag_words = {w for tag in tags for w in words(tag)}
    trigger = skill.get("trigger", "")
    trigger_words = set(words(trigger))
    flat_name = " ".join(words(name))

    score = 0.0
    if phrase and flat_name == phrase:
        score += 100
    elif phrase and len(terms) > 1 and phrase in flat_name:
        score += 30
    if phrase and len(terms) > 1 and phrase in " ".join(words(trigger)):
        score += 12
    matched = 0
    for term in terms:
        hit = False
        if term_in(term, name_words):
            score += 8
            hit = True
        if term_in(term, tag_words):
            score += 4
            hit = True
        if term_in(term, trigger_words):
            score += 2
            hit = True
        matched += hit
    if not matched:
        return 0.0
    # every term present beats a pile of partial matches on one term
    score *= matched / len(terms)
    if "collision" in (skill.get("flags") or []):
        score -= 0.5  # same name, different content elsewhere: prefer an unambiguous one on a tie
    return score


def search(index: dict, query: str, tag: str | None = None, collection: str | None = None,
           include_all: bool = False) -> list[Hit]:
    terms = query_terms(query)
    phrase = " ".join(words(query))
    hits: list[Hit] = []
    for skill in index.get("skills", []):
        flags = skill.get("flags") or []
        if not include_all and ("dup" in flags or "template" in flags):
            continue
        if tag and tag not in (skill.get("tags") or []):
            continue
        if collection and skill.get("collection") != collection:
            continue
        score = score_skill(skill, terms, phrase) if terms else 1.0
        if score > 0:
            hits.append(Hit(score, skill))
    # ties: the shallower copy first (a collection's own skill before its re-exports), then by name
    hits.sort(key=lambda h: (-h.score, h.skill.get("path", "").count("/"),
                             h.skill.get("name", "").lower(), h.skill.get("path", "")))
    return hits


def by_path(index: dict, paths: list[str]) -> tuple[list[Hit], list[str]]:
    """The skills with exactly these catalogue paths, in the order given, and the paths not found."""
    known = {skill.get("path"): skill for skill in index.get("skills", [])}
    hits, missing = [], []
    for path in paths:
        path = path.strip()
        path = path[2:] if path.startswith("./") else path
        if path in known:
            hits.append(Hit(1.0, known[path]))
        else:
            missing.append(path)
    return hits, missing


def load_index(path: Path = INDEX_PATH) -> dict:
    if not path.exists():
        raise FileNotFoundError(f"{path.relative_to(ROOT)} is missing; run `make catalog`")
    return json.loads(path.read_text(encoding="utf-8"))


def render_text(hits: list[Hit], total: int, width: int = 100) -> str:
    if not hits:
        return "No matching skills. Try fewer or broader words, or --all.\n"
    lines = []
    for rank, hit in enumerate(hits, 1):
        s = hit.skill
        tags = ", ".join(s.get("tags") or []) or "-"
        flags = " ".join(f"[{f}]" for f in s.get("flags") or [])
        lines.append(f"{rank:>2}. {s.get('name')}  ({s.get('collection')})  {flags}".rstrip())
        lines.append(f"    tags: {tags}")
        lines.append(f"    path: {s.get('path')}")
        trigger = " ".join(str(s.get("trigger", "")).split())
        if len(trigger) > width:
            trigger = trigger[: width - 1].rstrip() + "…"
        if trigger:
            lines.append(f"    {trigger}")
    more = f"; {total - len(hits)} more (raise --limit)" if total > len(hits) else ""
    lines.append(f"Showing {len(hits)} of {total} match(es){more}.")
    return "\n".join(lines) + "\n"


def _safety_gate():
    sys.path.insert(0, str(ROOT))
    from tools.build_starter_kits import SafetyGate  # noqa: E402  (heavy import, only for --install)
    return SafetyGate(ROOT)


def install(hits: list[Hit], dest: Path, dry_run: bool, force: bool, allow_flagged: bool,
            root: Path = ROOT, gate=None) -> int:
    dest = dest.expanduser()
    for hit in hits:
        name = str(hit.skill.get("name", ""))
        # no "/", no leading "." (so never "." or ".."), never empty: the target stays a child of DEST
        if not SAFE_NAME_RE.fullmatch(name):
            print(f"ERROR: {hit.skill.get('path')}: skill name {name!r} is not a safe directory name; "
                  "copy it by hand", file=sys.stderr)
            return 1
    names = [h.skill.get("name", "").lower() for h in hits]
    clashes = sorted({n for n in names if names.count(n) > 1})
    if clashes:
        print(f"ERROR: several hits are named {', '.join(clashes)}; they would overwrite each other. "
              "Narrow the query or use --collection.", file=sys.stderr)
        return 1
    planned: list[tuple[Path, Path]] = []
    for hit in hits:
        skill = hit.skill
        skill_file = root / skill["path"]
        skill_dir = skill_file.parent
        if skill_dir == root / "skills" / skill.get("collection", ""):
            print(f"ERROR: {skill['name']} is its collection's root skill; installing it would copy the "
                  f"whole repository. Copy what you need from {skill_dir.relative_to(root)} by hand.",
                  file=sys.stderr)
            return 1
        if not skill_file.exists():
            print(f"ERROR: {skill['path']} is not checked out; run ./setup.sh first", file=sys.stderr)
            return 1
        target = dest / skill["name"]
        if (target.exists() or target.is_symlink()) and not force:
            print(f"ERROR: {target} already exists (use --force to replace)", file=sys.stderr)
            return 1
        planned.append((skill_dir, target))
    if not allow_flagged:
        gate = gate or _safety_gate()
        kept = []
        for src, target in planned:
            if gate.flagged(src.relative_to(root).as_posix()):
                print(f"SKIP {src.relative_to(root)}: high/critical safety finding in its own files; "
                      "review catalog/SAFETY.md, then use --allow-flagged", file=sys.stderr)
            else:
                kept.append((src, target))
        planned = kept
    for src, target in planned:
        print(f"{'would copy' if dry_run else 'copy'} {src.relative_to(root)} -> {target}")
        if dry_run:
            continue
        if target.is_symlink() or target.is_file():
            target.unlink()  # a linked install (or a dangling link): replace the link, not its target
        elif target.exists():
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, target, symlinks=True)
    print(f"{'Planned' if dry_run else 'Installed'} {len(planned)} skill(s) into {dest}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("query", nargs="*", help="words to search for (name, tags, trigger)")
    parser.add_argument("--tag", help="only skills with this facet tag (see --list-tags)")
    parser.add_argument("--collection", help="only skills from this collection, e.g. empirical-research-skills")
    parser.add_argument("--limit", type=int, default=10, help="show at most this many (default 10; 0 = all)")
    parser.add_argument("--all", action="store_true", help="include rebundled duplicates and templates")
    parser.add_argument("--json", action="store_true", help="print the hits as JSON")
    parser.add_argument("--list-tags", action="store_true", help="list the facet tags and exit")
    parser.add_argument("--path", action="append", default=[], metavar="PATH",
                        help="select a skill by its exact path, e.g. skills/x/y/SKILL.md (repeatable)")
    parser.add_argument("--install", metavar="DEST", type=Path,
                        help="copy the listed skills' directories into DEST (e.g. ~/.claude/skills)")
    parser.add_argument("--dry-run", action="store_true", help="with --install: print the plan only")
    parser.add_argument("--force", action="store_true", help="with --install: replace existing skill dirs")
    parser.add_argument("--allow-flagged", action="store_true",
                        help="with --install: also copy skills the safety scanner flags")
    args = parser.parse_args(argv)

    try:
        index = load_index()
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if args.list_tags:
        counts: dict[str, int] = {}
        for skill in index.get("skills", []):
            if "dup" in (skill.get("flags") or []):
                continue
            for tag in skill.get("tags") or []:
                counts[tag] = counts.get(tag, 0) + 1
        for tag in sorted(counts, key=lambda t: (-counts[t], t)):
            print(f"{counts[tag]:>5}  {tag}")
        return 0
    if args.path:
        if args.query or args.tag or args.collection:
            parser.error("--path selects skills by path; drop the query, --tag and --collection")
        hits, missing = by_path(index, args.path)
        for path in missing:
            print(f"ERROR: no catalogued skill has the path {path!r} (see catalog/search-index.json)",
                  file=sys.stderr)
        if missing:
            return 1
        return finish(args, hits)
    if not args.query and not (args.tag or args.collection):
        parser.error("give a query, --tag, --collection or --path (or --list-tags)")
    if args.tag and args.tag not in index.get("tags", []):
        print(f"ERROR: unknown tag {args.tag!r}; known: {', '.join(index.get('tags', []))}", file=sys.stderr)
        return 1

    hits = search(index, " ".join(args.query), args.tag, args.collection, args.all)
    return finish(args, hits)


def finish(args: argparse.Namespace, hits: list[Hit]) -> int:
    """Print the hits (as text or JSON) and install them if asked."""
    shown = hits if args.limit <= 0 or args.path else hits[: args.limit]
    if args.json:
        print(json.dumps([dict(h.skill, score=round(h.score, 2)) for h in shown], indent=1, ensure_ascii=False))
    else:
        print(render_text(shown, len(hits)), end="")
    if args.install is not None:
        if not shown:
            print("ERROR: nothing to install", file=sys.stderr)
            return 1
        return install(shown, args.install, args.dry_run, args.force, args.allow_flagged)
    return 0 if hits else 1


if __name__ == "__main__":
    raise SystemExit(main())
