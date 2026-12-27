"""Safe line-tracking YAML parser for GitHub Actions workflows (FR-1)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_ALIAS_EVENTS = 100
MAX_EXPANDED_NODES = 10_000
MAX_MERGED_KEYS = 2_000
MAX_DEPTH = 40

Severity = Literal["error", "warning"]


class _AliasLimitError(yaml.YAMLError):
    """Raised when YAML aliases or merge keys exceed safe expansion caps."""


class _WorkflowSafeLoader(yaml.SafeLoader):
    """YAML 1.2-style SafeLoader keeping `on` as a string and rejecting duplicates/blowups."""

    def __init__(self, stream: str) -> None:
        super().__init__(stream)
        self.merged_keys = 0
        self.duplicate_keys: list[tuple[Any, int, int]] = []

    def flatten_mapping(self, node: yaml.MappingNode) -> None:
        merge: list[tuple[yaml.Node, yaml.Node]] = []
        index = 0
        while index < len(node.value):
            key_node, value_node = node.value[index]
            if key_node.tag == "tag:yaml.org,2002:merge":
                del node.value[index]
                before = len(merge)
                if isinstance(value_node, yaml.MappingNode):
                    self.flatten_mapping(value_node)
                    merge.extend(value_node.value)
                elif isinstance(value_node, yaml.SequenceNode):
                    submerge: list[list[tuple[yaml.Node, yaml.Node]]] = []
                    for subnode in value_node.value:
                        if not isinstance(subnode, yaml.MappingNode):
                            raise yaml.constructor.ConstructorError(
                                "while constructing a mapping",
                                node.start_mark,
                                f"expected a mapping for merging, but found {subnode.id}",
                                subnode.start_mark,
                            )
                        self.flatten_mapping(subnode)
                        submerge.append(subnode.value)
                    submerge.reverse()
                    for value in submerge:
                        merge.extend(value)
                else:
                    raise yaml.constructor.ConstructorError(
                        "while constructing a mapping",
                        node.start_mark,
                        f"expected a mapping or list of mappings for merging, but found {value_node.id}",
                        value_node.start_mark,
                    )
                self.merged_keys += len(merge) - before
                if self.merged_keys > MAX_MERGED_KEYS:
                    raise _AliasLimitError(f"YAML merge-key expansion exceeded cap ({MAX_MERGED_KEYS} merged entries)")
            elif key_node.tag == "tag:yaml.org,2002:value":
                key_node.tag = "tag:yaml.org,2002:str"
                index += 1
            else:
                index += 1
        if merge:
            node.value = merge + node.value

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
        # Detect duplicate explicit keys BEFORE flattening `<<:` merge keys so overrides stay valid.
        explicit_seen: dict[tuple[type[Any], Any], int] = {}
        for key_node, _ in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                continue
            if key_node.tag == "tag:yaml.org,2002:value":
                key_node.tag = "tag:yaml.org,2002:str"
            key = self.construct_object(key_node, deep=deep)
            try:
                sig = (type(key), key)
                hash(sig)
            except TypeError as exc:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found unhashable key ({exc})",
                    key_node.start_mark,
                ) from exc
            line = key_node.start_mark.line + 1
            if sig in explicit_seen:
                self.duplicate_keys.append((key, explicit_seen[sig], line))
            else:
                explicit_seen[sig] = line

        self.flatten_mapping(node)
        mapping: dict[Any, Any] = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            try:
                hash(key)
            except TypeError as exc:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"found unhashable key ({exc})",
                    key_node.start_mark,
                ) from exc
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping


_WorkflowSafeLoader.yaml_implicit_resolvers = {
    ch: [(tag, pat) for tag, pat in resolvers if tag != "tag:yaml.org,2002:bool"]
    for ch, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
for _ch in ("t", "T", "f", "F"):
    _WorkflowSafeLoader.yaml_implicit_resolvers.setdefault(_ch, []).append(
        ("tag:yaml.org,2002:bool", re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"))
    )


@dataclass
class Diagnostic:
    """Single lint, contract, parse, or policy finding."""

    rule_id: str
    severity: Severity
    message: str
    file: str
    line: int
    repo: str = ""
    job: str = ""
    hint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "file": self.file,
            "hint": self.hint,
            "job": self.job,
            "line": self.line,
            "message": self.message,
            "repo": self.repo,
            "rule_id": self.rule_id,
            "severity": self.severity,
        }


@dataclass
class ParsedWorkflow:
    """Parsed workflow YAML with line tracking and parse/structural diagnostics."""

    path: str
    repo: str
    data: dict[str, Any] | None
    line_map: dict[tuple[str, ...], int] = field(default_factory=dict)
    diagnostics: list[Diagnostic] = field(default_factory=list)
    raw_text: str = ""

    def line_of(self, *path: str, default: int = 1) -> int:
        return self.line_map.get(path, default)


def _check_alias_events(text: str) -> None:
    count = 0
    for event in yaml.parse(text, Loader=_WorkflowSafeLoader):
        if isinstance(event, yaml.AliasEvent):
            count += 1
            if count > MAX_ALIAS_EVENTS:
                raise _AliasLimitError(f"YAML alias count exceeded cap ({MAX_ALIAS_EVENTS})")


def _check_node_expansion(node: yaml.Node | None) -> None:
    if node is None:
        return
    visited_count = 0

    def _walk(cur: yaml.Node, stack: set[int], depth: int) -> None:
        nonlocal visited_count
        visited_count += 1
        if visited_count > MAX_EXPANDED_NODES:
            raise _AliasLimitError(f"YAML alias expansion exceeded cap ({MAX_EXPANDED_NODES} nodes)")
        if depth > MAX_DEPTH:
            raise _AliasLimitError(f"YAML nesting depth exceeded cap ({MAX_DEPTH})")
        nid = id(cur)
        if nid in stack:
            raise _AliasLimitError("YAML cyclic alias detected")
        stack.add(nid)
        try:
            if isinstance(cur, yaml.MappingNode):
                for k, v in cur.value:
                    _walk(k, stack, depth + 1)
                    _walk(v, stack, depth + 1)
            elif isinstance(cur, yaml.SequenceNode):
                for item in cur.value:
                    _walk(item, stack, depth + 1)
        finally:
            stack.remove(nid)

    _walk(node, set(), 0)


def _record_lines(node: yaml.Node | None, prefix: tuple[str, ...], out: dict[tuple[str, ...], int]) -> None:
    if isinstance(node, yaml.MappingNode):
        for k_node, v_node in node.value:
            key = str(k_node.value)
            path = (*prefix, key)
            out.setdefault(path, k_node.start_mark.line + 1)
            _record_lines(v_node, path, out)
    elif isinstance(node, yaml.SequenceNode):
        for idx, item in enumerate(node.value):
            path = (*prefix, str(idx))
            out.setdefault(path, item.start_mark.line + 1)
            _record_lines(item, path, out)


def safe_load_yaml(text: str) -> tuple[Any, dict[tuple[str, ...], int], list[tuple[Any, int, int]]]:
    """Load YAML safely with duplicate-key reporting, alias guards, and line tracking."""
    _check_alias_events(text)
    loader = _WorkflowSafeLoader(text)
    try:
        node = loader.get_single_node()
        _check_node_expansion(node)
        line_map: dict[tuple[str, ...], int] = {}
        _record_lines(node, (), line_map)
        data = loader.construct_document(node) if node is not None else None
        return data, line_map, loader.duplicate_keys
    finally:
        loader.dispose()


def _strip_inline_comment(scalar: str) -> str:
    """Strip a YAML inline comment (` #...` or `\\t#...`) in linear time without regex backtracking."""
    cut = len(scalar)
    for sep in (" #", "\t#"):
        pos = scalar.find(sep)
        if pos != -1 and pos < cut:
            cut = pos
    return scalar[:cut].rstrip(" \t")


def _extract_unquoted_run_scalar(line: str) -> str | None:
    """Return the unquoted scalar after `[ - ] run: `, or None (linear scan, zero regex)."""
    s = line.lstrip(" \t")
    if s.startswith("-"):
        after_dash = s[1:]
        if not after_dash or after_dash[0] not in (" ", "\t"):
            return None
        s = after_dash.lstrip(" \t")
    if not s.startswith("run:"):
        return None
    after_key = s[4:]
    if not after_key or after_key[0] not in (" ", "\t"):
        return None
    value = after_key.lstrip(" \t").rstrip("\r\n")
    if not value or value[0] in ("|", ">", "'", '"'):
        return None
    return value


def _detect_issue_90_line(raw_text: str, problem_line: int | None) -> int | None:
    lines = raw_text.splitlines()
    candidates: list[int] = []
    if problem_line is not None:
        for delta in (0, -1, 1):
            idx = problem_line - 1 + delta
            if 0 <= idx < len(lines):
                candidates.append(idx)
    else:
        candidates = list(range(len(lines)))

    for idx in candidates:
        value = _extract_unquoted_run_scalar(lines[idx])
        if value is not None and ": " in _strip_inline_comment(value):
            return idx + 1
    return None


def _validate_structure(parsed: ParsedWorkflow) -> None:
    data = parsed.data
    if not isinstance(data, dict):
        parsed.diagnostics.append(
            Diagnostic(
                rule_id="WL003",
                severity="error",
                message="Workflow top-level document must be a YAML mapping",
                file=parsed.path,
                line=1,
                repo=parsed.repo,
            )
        )
        return

    jobs = data.get("jobs")
    if not isinstance(jobs, dict) or len(jobs) == 0:
        parsed.diagnostics.append(
            Diagnostic(
                rule_id="WL003",
                severity="error",
                message="Workflow must declare a non-empty 'jobs:' mapping",
                file=parsed.path,
                line=parsed.line_of("jobs", default=1),
                repo=parsed.repo,
            )
        )
        return

    for job_id, job_def in jobs.items():
        job_key = str(job_id)
        job_line = parsed.line_of("jobs", job_key, default=1)
        if not isinstance(job_def, dict):
            parsed.diagnostics.append(
                Diagnostic(
                    rule_id="WL003",
                    severity="error",
                    message=f"Job '{job_key}' definition must be a YAML mapping",
                    file=parsed.path,
                    line=job_line,
                    repo=parsed.repo,
                    job=job_key,
                )
            )
            continue
        steps = job_def.get("steps")
        if isinstance(steps, list):
            for idx, step in enumerate(steps):
                if isinstance(step, dict) and "run" in step and not isinstance(step["run"], str):
                    run_line = parsed.line_of("jobs", job_key, "steps", str(idx), "run", default=job_line)
                    parsed.diagnostics.append(
                        Diagnostic(
                            rule_id="WL002",
                            severity="error",
                            message=(
                                "Step 'run:' value parsed as a non-string (likely unquoted ': ' — #90 class); "
                                "quote the scalar or use a block scalar ('run: |')"
                            ),
                            file=parsed.path,
                            line=run_line,
                            repo=parsed.repo,
                            job=job_key,
                            hint="Use `run: |` or wrap the command in quotes.",
                        )
                    )


def parse_workflow_text(text: str, path: str, repo: str = "") -> ParsedWorkflow:
    """Parse workflow YAML text and return structured data plus diagnostics."""
    encoded_size = len(text.encode("utf-8"))
    if encoded_size > MAX_FILE_BYTES:
        return ParsedWorkflow(
            path=path,
            repo=repo,
            data=None,
            raw_text="",
            diagnostics=[
                Diagnostic(
                    rule_id="WL001",
                    severity="error",
                    message=f"Workflow file exceeds maximum size cap ({encoded_size} > {MAX_FILE_BYTES} bytes)",
                    file=path,
                    line=1,
                    repo=repo,
                )
            ],
        )

    try:
        data, line_map, dups = safe_load_yaml(text)
    except _AliasLimitError as exc:
        return ParsedWorkflow(
            path=path,
            repo=repo,
            data=None,
            raw_text=text,
            diagnostics=[
                Diagnostic(
                    rule_id="WL001",
                    severity="error",
                    message=str(exc),
                    file=path,
                    line=1,
                    repo=repo,
                )
            ],
        )
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        problem_line = (mark.line + 1) if mark is not None else 1
        issue90_line = _detect_issue_90_line(text, problem_line)
        if issue90_line is not None:
            diag = Diagnostic(
                rule_id="WL002",
                severity="error",
                message=(
                    f"Unquoted ': ' in 'run:' scalar causes YAML parse failure (#90 class) at line {issue90_line}"
                ),
                file=path,
                line=issue90_line,
                repo=repo,
                hint="Quote the 'run:' string or use a block scalar ('run: |').",
            )
        else:
            detail = getattr(exc, "problem", None) or str(exc).splitlines()[0]
            diag = Diagnostic(
                rule_id="WL001",
                severity="error",
                message=f"YAML syntax error: {detail}",
                file=path,
                line=problem_line,
                repo=repo,
            )
        return ParsedWorkflow(path=path, repo=repo, data=None, raw_text=text, diagnostics=[diag])

    diags = [
        Diagnostic(
            rule_id="WL001",
            severity="error",
            message=f"Duplicate YAML key '{key}' (first defined on line {first_line})",
            file=path,
            line=dup_line,
            repo=repo,
        )
        for key, first_line, dup_line in dups
    ]
    parsed = ParsedWorkflow(
        path=path,
        repo=repo,
        data=data if isinstance(data, dict) else None,
        line_map=line_map,
        diagnostics=diags,
        raw_text=text,
    )
    if not isinstance(data, dict):
        parsed.diagnostics.append(
            Diagnostic(
                rule_id="WL003",
                severity="error",
                message="Workflow top-level document must be a YAML mapping",
                file=path,
                line=1,
                repo=repo,
            )
        )
        return parsed
    _validate_structure(parsed)
    return parsed


def parse_workflow_file(file_path: Path, path: str | None = None, repo: str = "") -> ParsedWorkflow:
    """Read and parse a workflow YAML file with a pre-read size cap."""
    display_path = path or str(file_path)
    try:
        size = file_path.stat().st_size
        if size > MAX_FILE_BYTES:
            return ParsedWorkflow(
                path=display_path,
                repo=repo,
                data=None,
                diagnostics=[
                    Diagnostic(
                        rule_id="WL001",
                        severity="error",
                        message=f"Workflow file exceeds maximum size cap ({size} > {MAX_FILE_BYTES} bytes)",
                        file=display_path,
                        line=1,
                        repo=repo,
                    )
                ],
            )
        text = file_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return ParsedWorkflow(
            path=display_path,
            repo=repo,
            data=None,
            diagnostics=[
                Diagnostic(
                    rule_id="WL001",
                    severity="error",
                    message=f"Unable to read workflow file: {exc}",
                    file=display_path,
                    line=1,
                    repo=repo,
                )
            ],
        )
    return parse_workflow_text(text, path=display_path, repo=repo)
