"""Skill resolution: built-in + workspace skills, shared by chat wiring.

A *skill* is a folder holding ``SKILL.md`` (a YAML frontmatter block
with ``name`` / ``description`` plus a markdown body of instructions)
and optionally bundled resources. Two skill roots exist, in resolution
order:

1. **Built-in skills** — bundled with the RalphMan package itself
   (``ralphman/skills/<name>/SKILL.md``), shipped via the dist build.
   Server-resolved: immune to the chat's workspace scope. Platform
   knowledge about USING RalphMan's board.
2. **Workspace skills** — ``<workspace>/<skillsDir>/<name>/SKILL.md``,
   workspace-relative and per-workspace. The folder name comes from
   the ``skillsDir`` settings key (a workspace-relative path,
   default :data:`WORKSPACE_DIR_NAME`). A workspace skill with the
   SAME NAME as a built-in OVERRIDES it (workspace wins).

Progressive disclosure: level 1 is the always-in-context listing
(:func:`build_skill_listing`, one cheap line per skill, origin
labelled so an override is visible); level 2 is the full ``SKILL.md``
read on demand through the ``read_skill`` tool
(:func:`read_skill_text`). Both level-2 call sites' result headers
come from :func:`read_skill_header` — one format, which names the
skill's absolute directory so bundled resources are reachable.

Settings seam — enable maps are PER CONSUMER (``"chat"``, ``"loop"``,
or ``"subagent"``; the consumer argument defaults to ``"chat"`` so
existing call sites keep working):
``settings["skills"][<consumer>]`` maps skill names to enable flags.
The default state per consumer lives in
:data:`DEFAULT_DISABLED_BY_CONSUMER`, keyed explicitly:

* chat enables everything;
* the loop enables everything except :data:`LOOP_DEFAULT_DISABLED`
  (board-orchestration skills that are not loop work skills);
* the subagent enables NOTHING by default
  (:data:`SUBAGENT_DEFAULT_DISABLED`): it has no board and no parent
  context, so a skill reaches it only through an explicit opt-in
  (the inverse of chat's default, encoded in the mapping, never
  emergent from a boolean expression).

A legacy FLAT map (name -> bool entries at the top level of the
``skills`` key) carries no per-consumer preference and is IGNORED
entirely — the per-consumer defaults apply. Missing, malformed, or
absent keys mean "the defaults for that consumer"; the helpers never
break a caller over a settings value. A future enable/disable UI can
write the same keys without rework.
"""

from __future__ import annotations

import os
import re

#: The frontmatter file inside a skill folder.
SKILL_FILE = "SKILL.md"

#: The built-in root: the ``skills/`` folder beside this package under
#: the src layout (``src/ralphman/skills``), shipped with RalphMan (the
#: dist build copies the whole tree).
BUILT_IN_ROOT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "skills")

#: The default workspace-relative folder holding workspace skills (the
#: ``skillsDir`` settings key falls back to this when absent or bad).
WORKSPACE_DIR_NAME = ".skills"

#: Skills that are OFF for the loop consumer when its enable map does
#: not mention them: parent-side playbooks (board orchestration,
#: subagent spawning), not loop work skills. The rule generalizes:
#: every new built-in skill must be explicitly classified per
#: consumer — an unclassified name defaults ON for the loop.
LOOP_DEFAULT_DISABLED = frozenset(
    ("goal-drafting", "working-with-the-board", "subagent-delegation"))

#: Skills that are OFF for the subagent consumer by default: every
#: built-in skill ships disabled for the subagent, so a brief hands a
#: subagent a playbook only through an explicit opt-in (an explicit
#: ``true`` re-enables). The board-orchestration skills are
#: parent-side playbooks and a subagent has no board write tools, so
#: none of the built-ins apply here.
SUBAGENT_DEFAULT_DISABLED = frozenset(
    ("goal-drafting", "working-with-the-board", "subagent-delegation"))

#: The per-consumer default-disabled mapping: the single source of
#: truth for "what does an absent name mean for this consumer".
#: Chat has no entry (everything enabled by default).
DEFAULT_DISABLED_BY_CONSUMER = {
    "loop": LOOP_DEFAULT_DISABLED,
    "subagent": SUBAGENT_DEFAULT_DISABLED,
}

#: Origin labels used by the level-1 listing.
ORIGIN_BUILT_IN = "built-in"
ORIGIN_WORKSPACE = "workspace"

#: A skill name is a single safe path component (the folder name under
#: a skill root). Same discipline as ``shared.prompt_files``: no
#: absolute paths, drive letters, UNC forms, ``..`` components, or
#: separators — a name is a name, never a path.
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

#: Per-read cap for a skill body. Skills are instructions, not data
#: dumps; the cap only bounds a pathological file.
DEFAULT_MAX_SKILL_CHARS = 200000


def is_safe_skill_name(name) -> bool:
    """Return True when ``name`` is a safe single-component skill name.

    Mirrors the ``shared.prompt_files`` safe-path discipline: absolute
    paths (POSIX and Windows), drive-letter and UNC forms, ``..``
    components, separators, and whitespace are all rejected, as is
    anything that is not a plain identifier-ish folder name.
    """
    if not isinstance(name, str) or not name.strip():
        return False
    if not _NAME_RE.match(name):
        return False
    # ``..`` can never match the regex above (dots are only allowed
    # after the first character and never as a whole component), but
    # the explicit rejection keeps the intent auditable.
    return name not in (".", "..")


def _parse_frontmatter(text: str) -> dict:
    """Parse the ``---`` YAML frontmatter block of a SKILL.md.

    Deliberately minimal: only ``key: value`` lines matter (the two
    keys the listing shows). A missing block or unparsable line yields
    an empty/trimmed value rather than raising — a malformed skill
    file degrades, it never breaks the turn.
    """
    meta: dict = {}
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return meta
    for line in lines[1:]:
        stripped = line.strip()
        if stripped == "---":
            break
        if ":" in stripped:
            key, _, value = stripped.partition(":")
            meta[key.strip()] = value.strip().strip("\"'")
    return meta


def _read_skill_file(path: str) -> str | None:
    """Read one SKILL.md; ``None`` when missing or unreadable."""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except (OSError, ValueError):
        return None


def _skill_meta(root: str, name: str) -> dict | None:
    """Parse ``root/name/SKILL.md`` frontmatter; ``None`` when absent."""
    text = _read_skill_file(os.path.join(root, name, SKILL_FILE))
    if text is None:
        return None
    return {"name": name, "meta": _parse_frontmatter(text)}


def _consumer_enabled(settings: dict, consumer: str, name: str) -> bool:
    """Whether ``name`` is enabled for ``consumer``.

    Reads the per-consumer map (``settings["skills"][consumer]``);
    a name absent from the map (or an unreadable map) falls back to
    the consumer's default-disabled set
    (:data:`DEFAULT_DISABLED_BY_CONSUMER`). A legacy flat map is
    never consulted (see the module docstring).
    """
    raw = (settings or {}).get("skills")
    if isinstance(raw, dict):
        per_consumer = raw.get(consumer)
        if isinstance(per_consumer, dict) and name in per_consumer:
            flag = per_consumer[name]
            return not (flag is False
                        or (isinstance(flag, str)
                            and flag.strip().lower() == "false"))
    return name not in DEFAULT_DISABLED_BY_CONSUMER.get(consumer, frozenset())


def _disabled_names(settings: dict, consumer: str = "chat") -> set:
    """The set of skill names DISABLED for ``consumer``.

    Union of the consumer's default-disabled set
    (:data:`DEFAULT_DISABLED_BY_CONSUMER`) and the discoverable
    disabled names (the per-consumer map's ``False`` entries —
    unknown-but-safe names included). A name listed ``True``
    overrides the default back on. Tolerant by contract: a missing,
    non-dict, or malformed value never raises — it just falls back
    to the defaults.
    """
    disabled: set = set(
        DEFAULT_DISABLED_BY_CONSUMER.get(consumer, frozenset()))
    raw = (settings or {}).get("skills")
    if isinstance(raw, dict):
        per_consumer = raw.get(consumer)
        if isinstance(per_consumer, dict):
            for name, flag in per_consumer.items():
                if not isinstance(name, str):
                    continue
                explicit_off = flag is False or (
                    isinstance(flag, str)
                    and flag.strip().lower() == "false")
                if explicit_off:
                    disabled.add(name)
                elif name in disabled:
                    disabled.discard(name)
    return disabled


def _skill_root(workspace, settings: dict = None):
    """The workspace skill root for this turn, or ``None``.

    Joins the ``skillsDir`` settings key under the workspace root; a
    non-string or blank value falls back to :data:`WORKSPACE_DIR_NAME`
    (the resolver must never break over a bad settings value).
    """
    if not workspace:
        return None
    folder = (settings or {}).get("skillsDir")
    if not isinstance(folder, str) or not folder.strip():
        folder = WORKSPACE_DIR_NAME
    return os.path.join(str(workspace), folder.strip())


def discover_skills(workspace, settings: dict = None,
                    consumer: str = "chat") -> list[dict]:
    """Return the resolvable skills for ``workspace``, ordered.

    Workspace skills come first (they override), then built-ins that
    the workspace does not shadow. Entries with no readable
    ``SKILL.md`` are skipped. Names disabled for ``consumer`` are
    omitted entirely (level-1 listing and resolution read the same
    filter). Each entry is
    ``{"name", "description", "origin"}``.
    """
    disabled = _disabled_names(settings, consumer)
    entries: list[dict] = []
    seen: set = set()
    for root, origin in (
            (_skill_root(workspace, settings), ORIGIN_WORKSPACE),
            (BUILT_IN_ROOT, ORIGIN_BUILT_IN)):
        if not root or not os.path.isdir(root):
            continue
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for name in names:
            if name in seen or name in disabled:
                continue
            found = _skill_meta(root, name)
            if found is None:
                continue
            seen.add(name)
            description = found["meta"].get("description", "")
            entries.append({"name": name,
                            "description": description,
                            "origin": origin})
    return entries


def list_all_skills(workspace, settings: dict = None,
                    consumer: str = "chat") -> list[dict]:
    """Every skill name resolvable for ``workspace``, enabled or not.

    Same discovery as :func:`discover_skills` (workspace skills first,
    then non-shadowed built-ins), but WITHOUT the disabled filter:
    each entry additionally carries ``enabled`` (per
    :func:`_disabled_names` for ``consumer``). The settings UI uses
    this to keep disabled skills visible (re-enableable); resolution
    and the level-1 listing keep using the filtered
    :func:`discover_skills`.
    """
    disabled = _disabled_names(settings, consumer)
    entries: list[dict] = []
    seen: set = set()
    for root, origin in (
            (_skill_root(workspace, settings), ORIGIN_WORKSPACE),
            (BUILT_IN_ROOT, ORIGIN_BUILT_IN)):
        if not root or not os.path.isdir(root):
            continue
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for name in names:
            if name in seen:
                continue
            found = _skill_meta(root, name)
            if found is None:
                continue
            seen.add(name)
            entries.append({"name": name,
                            "description": found["meta"].get("description", ""),
                            "origin": origin,
                            "enabled": name not in disabled})
    return entries


def read_skill_text(name, workspace, settings: dict = None,
                    max_chars: int = DEFAULT_MAX_SKILL_CHARS,
                    consumer: str = "chat"):
    """Resolve ``name`` and return ``(content, origin, directory)``, or raise.

    ``directory`` is the skill's absolute folder path (the dirname of
    the resolved ``SKILL.md``): skills may bundle resources (scripts,
    docs) beside the markdown, and callers surface the location so an
    agent can reach them. Resolution order: the workspace's skills
    folder (``skillsDir``) first, then the built-in root — a workspace
    skill with the same name overrides the built-in. ``ValueError``
    for a rejected name (path traversal, absolute paths, separators,
    blank) or a skill that does not resolve / is disabled for
    ``consumer`` / carries no readable ``SKILL.md``.
    """
    if not is_safe_skill_name(name):
        raise ValueError(
            "invalid skill name %r: a skill name is a single folder "
            "name (letters, digits, dot, dash, underscore); paths are "
            "never accepted" % (name,))
    if not _consumer_enabled(settings, consumer, name):
        raise ValueError("skill %r is disabled for %r in settings"
                         % (name, consumer))
    roots = []
    workspace_root = _skill_root(workspace, settings)
    if workspace_root:
        roots.append((workspace_root, ORIGIN_WORKSPACE))
    roots.append((BUILT_IN_ROOT, ORIGIN_BUILT_IN))
    for root, origin in roots:
        text = _read_skill_file(os.path.join(root, name, SKILL_FILE))
        if text is None:
            continue
        if len(text) > max_chars:
            text = text[:max_chars] + "\n\n... [truncated]"
        directory = os.path.dirname(os.path.join(root, name, SKILL_FILE))
        return text, origin, directory
    raise ValueError("no skill named %r found" % (name,))


def read_skill_header(origin: str, name: str, directory: str) -> str:
    """The ``read_skill`` result header: origin label, name, and the
    skill's absolute directory. One shared formatter so the four
    host seams (chat engine, loop, subagent, tool function) cannot
    drift on the result shape. The directory is absolute for both
    origins: the built-in root lives outside the workspace, and only
    an absolute path is uniformly actionable for the agent.
    """
    return ("[%s skill: %s]\ndirectory: %s\n\n"
            % (origin, name, directory))


def build_skill_listing(settings: dict = None, workspace=None,
                        consumer: str = "chat") -> str | None:
    """The level-1 listing text, or ``None`` when there is nothing to show.

    One line per skill — ``- <name>: <description> (<origin>)`` — under
    a two-line preamble naming the ``read_skill`` tool. Level 1 is
    deliberately cheap: name + description only, no bodies. ``None``
    when every skill is disabled for ``consumer`` (the caller then
    omits the block entirely) or when nothing resolves — so a
    restrictive consumer (subagent: everything off by default) pays no
    prompt cost until the user enables something.
    """
    entries = discover_skills(workspace, settings=settings,
                              consumer=consumer)
    if not entries:
        return None
    lines = [
        "Skills available (on-demand instructions; read one with the "
        "read_skill tool before applying it — the read reports the "
        "skill's directory, where its bundled resources live):",
    ]
    for entry in entries:
        description = " ".join(entry["description"].split())
        if description:
            lines.append("- %s: %s (%s)" % (entry["name"], description,
                                            entry["origin"]))
        else:
            lines.append("- %s (%s)" % (entry["name"], entry["origin"]))
    return "\n".join(lines)
