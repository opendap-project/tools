"""The OpenDAP PCB craft rules as data: load tools/craft/rules.toml and render the standard's tables.

rules.toml (schema opendap.craft-rules/v1, schemas/craft-rules.schema.json) holds every CRAFT rule
of the craft standard with its level, text, value, reason, source and enforcement, and the limits the
checks read. The craft checks import this module; `odw craft rules render` writes the standard's
rule tables from it, between the markers

    <!-- >>> odw craft rules §<section>: ... -->
    <!-- <<< odw craft rules -->

(the `odapkit craft rules` markers written before them are still read, and a render rewrites them), and
`odw craft rules limits` checks a consumer's copy of CRAFT limits (opendap.craft-limits/v1, such as the
libs generator's data file) against it.

Runs on Python 3.9 (KiCad's bundled Python, which has no tomllib): without tomllib the file is read
through $ODAP_PYTHON (default python3; $ODAPKIT_PYTHON3 is still read), as the checks read their configuration.
"""
import json
import os
import re
import subprocess
import sys

RULES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rules.toml")
SCHEMA = "opendap.craft-rules/v1"
COLUMNS = ("ID", "Level", "Rule", "Value", "Why", "Source", "Enforcement")
FIELDS = ("id", "level", "rule", "value", "why", "source", "enforcement")
BEGIN = "<!-- >>> odw craft rules §{section}: rendered from tools electronics/craft/rules.toml; edit it, not this table -->"
END = "<!-- <<< odw craft rules -->"
BLOCK = re.compile(r"<!-- >>> (?:odw|odapkit) craft rules §(?P<section>[0-9.]+):[^\n]*-->\n(?P<body>.*?)"
                   r"<!-- <<< (?:odw|odapkit) craft rules -->", re.S)
LIMITS_SCHEMA = "opendap.craft-limits/v1"


def _read_toml(path):
    try:
        import tomllib  # Python 3.11+
        with open(path, "rb") as fh:
            return tomllib.load(fh)
    except ImportError:
        py = os.environ.get("ODAP_PYTHON") or os.environ.get("ODAPKIT_PYTHON3") or "python3"
        res = subprocess.run([py, "-c", "import json,sys,tomllib;print(json.dumps(tomllib.load(open(sys.argv[1],'rb'))))", path],
                             capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"cannot read {path} (needs Python 3.11+ as $ODAP_PYTHON): {res.stderr.strip()}")
        return json.loads(res.stdout)


class Rules:
    """The rule set: levels, the standard's URL, and each rule by ID."""

    def __init__(self, data):
        if data.get("schema") != SCHEMA:
            raise ValueError(f"rules: schema {data.get('schema')!r}, expected {SCHEMA!r}")
        self.spec = data["spec"]
        self.levels = tuple(data["levels"])
        self.rules = list(data["rule"])
        self.by_id = {}
        for r in self.rules:
            if r["id"] in self.by_id:
                raise ValueError(f"rules: {r['id']} twice")
            if r["level"] not in self.levels:
                raise ValueError(f"rules: {r['id']} level {r['level']!r} not in {self.levels}")
            self.by_id[r["id"]] = r

    def level(self, rule_id):
        return self.by_id[rule_id]["level"]

    def limit(self, rule_id, key):
        """A limit stated in the rule's row; KeyError if the data does not carry it."""
        return self.by_id[rule_id]["limits"][key]

    def series(self, rule_id, lo, step, hi):
        """The values from limit lo to limit hi in steps of limit step, both ends included."""
        a, d, b = (self.limit(rule_id, k) for k in (lo, step, hi))
        return tuple(round(a + k * d, 4) for k in range(int(round((b - a) / d)) + 1))

    def sections(self):
        out = []
        for r in self.rules:
            if r["section"] not in out:
                out.append(r["section"])
        return out

    def table(self, section):
        """The Markdown table of one section of the standard."""
        rows = [r for r in self.rules if r["section"] == section]
        if not rows:
            raise KeyError(f"no rules in section {section}")
        lines = ["| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
        for r in rows:
            cells = [r[f] for f in FIELDS]
            for c in cells:
                if "|" in c or "\n" in c:
                    raise ValueError(f"rules: {r['id']}: a cell holds '|' or a newline")
            lines.append("| " + " | ".join(cells) + " |")
        return "\n".join(lines) + "\n"


def load(path=RULES):
    return Rules(_read_toml(path))


def render(text, rules):
    """The standard with every marked table rendered from the rules. Each section with rules is
    marked exactly once."""
    found = []

    def block(m):
        sec = m.group("section")
        found.append(sec)
        return BEGIN.format(section=sec) + "\n\n" + rules.table(sec) + "\n" + END

    out = BLOCK.sub(block, text)
    missing = [s for s in rules.sections() if s not in found]
    twice = sorted({s for s in found if found.count(s) > 1})
    if missing or twice:
        raise ValueError("marked tables: " + "; ".join(
            ([f"missing §{', §'.join(missing)}"] if missing else []) + ([f"twice §{', §'.join(twice)}"] if twice else [])))
    return out


def limit_mismatches(data, rules):
    """Each limit of a consumer's copy (opendap.craft-limits/v1) that the rules data does not state the same, as one
    line naming the rule and the limit."""
    if data.get("schema") != LIMITS_SCHEMA:
        raise ValueError(f"schema {data.get('schema')!r}, expected {LIMITS_SCHEMA!r}")
    out = []
    for rule_id, limits in data.get("limits", {}).items():
        rule = rules.by_id.get(rule_id)
        if rule is None:
            out.append(f"{rule_id}: no such rule in rules.toml")
            continue
        stated = rule.get("limits", {})
        for key, value in limits.items():
            if key not in stated:
                out.append(f"{rule_id} {key}: not a limit of the rule in rules.toml")
            elif value != stated[key]:
                out.append(f"{rule_id} {key}: {value!r}, rules.toml {stated[key]!r}")
    return out


USAGE = """usage: odw craft rules render SPEC.md [--check] [--rules FILE] [--json]
       odw craft rules limits FILE [--rules FILE] [--json]

render writes the standard's rule tables in SPEC.md from the rules data (default tools/craft/rules.toml),
between their `odw craft rules` markers; --check only reports a stale table (exit 1). --json prints
opendap.craft-rules-render/v1: spec, current, written.
limits checks FILE, a copy of CRAFT limits (opendap.craft-limits/v1: [limits] "CRAFT-nn" = { key = value }),
against the rules data and names each rule and limit that differs (exit 1). --json prints
opendap.craft-limits-check/v1: file, current, mismatches.

Example: odw craft rules render docs/specs/pcb-craft-standard.md --check --json
Exit status: 0 current or written, 1 stale, differing or invalid, 2 usage error."""


def _usage_error(message):
    print(f"odw craft rules: error input.invalid: {message}\n  hint: {USAGE.splitlines()[0]}\n"
          "  fix: odw craft rules --help", file=sys.stderr)
    return 2


def _render(spec, path, check, as_json):
    with open(spec, encoding="utf-8") as fh:
        text = fh.read()
    try:
        out = render(text, load(path))
    except (ValueError, KeyError) as e:
        print(f"odw craft rules: {spec}: {e}", file=sys.stderr)
        return 1
    written = not check and out != text
    if as_json:
        print(json.dumps({"schema": "opendap.craft-rules-render/v1", "spec": spec, "current": out == text,
                          "written": written}))
    if check:
        if out != text:
            print(f"odw craft rules: {spec} is not current (run: odw craft rules render {spec})", file=sys.stderr)
            return 1
        return 0
    if written:
        with open(spec, "w", encoding="utf-8") as fh:
            fh.write(out)
    return 0


def _limits(path_in, path, as_json):
    try:
        found = limit_mismatches(_read_toml(path_in), load(path))
    except (ValueError, KeyError, RuntimeError, OSError) as e:
        print(f"odw craft rules: {path_in}: {e}", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps({"schema": "opendap.craft-limits-check/v1", "file": path_in, "current": not found,
                          "mismatches": found}))
    for line in found:
        print(f"odw craft rules: {path_in}: {line}", file=sys.stderr)
    return 1 if found else 0


def main(argv):
    args = list(argv)
    if any(a in ("-h", "--help") for a in args):
        print(USAGE)
        return 0
    check, as_json = "--check" in args, "--json" in args
    args = [a for a in args if a not in ("--check", "--json")]
    path = RULES
    if "--rules" in args:
        i = args.index("--rules")
        if i + 1 >= len(args):
            return _usage_error("--rules needs a FILE")
        path = args[i + 1]
        del args[i:i + 2]
    flags = [a for a in args if a.startswith("-")]
    if flags:
        return _usage_error(f"unknown flag {flags[0]}")
    if len(args) == 2 and args[0] == "render":
        return _render(args[1], path, check, as_json)
    if len(args) == 2 and args[0] == "limits" and not check:
        return _limits(args[1], path, as_json)
    return _usage_error("render SPEC.md or limits FILE")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
