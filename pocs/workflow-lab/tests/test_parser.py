"""Tests for safe line-tracking YAML parser (FR-1)."""

from pathlib import Path

from parser import MAX_FILE_BYTES, parse_workflow_file, parse_workflow_text


def test_valid_workflow_tracks_line_numbers() -> None:
    src = (
        "name: CI\n"
        "on:\n"
        "  push:\n"
        "    branches: [main]\n"
        "permissions: {}\n"
        "jobs:\n"
        "  build:\n"
        "    runs-on: ubuntu-latest\n"
        "    timeout-minutes: 10\n"
        "    steps:\n"
        "      - name: Hello\n"
        "        run: echo ok\n"
    )
    parsed = parse_workflow_text(src, path=".github/workflows/ci.yml", repo="org/app")
    assert parsed.diagnostics == []
    assert parsed.data is not None
    assert "on" in parsed.data
    assert True not in parsed.data
    assert parsed.line_of("jobs", "build") == 7
    assert parsed.line_of("jobs", "build", "steps", "0", "run") == 12


def test_issue_90_unquoted_colon_space_in_run_reported_with_line() -> None:
    src = (
        "name: Broken\n"
        "on: push\n"
        "jobs:\n"
        "  test:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - name: Log status\n"
        "        run: echo status: ok\n"
    )
    parsed = parse_workflow_text(src, path=".github/workflows/broken.yml")
    assert parsed.data is None
    assert any(d.rule_id == "WL002" and d.line == 8 and "#90" in d.message for d in parsed.diagnostics)


def test_issue_90_quoted_run_passes() -> None:
    src = (
        "name: Fixed\n"
        "on: push\n"
        "jobs:\n"
        "  test:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - name: Log status\n"
        '        run: "echo status: ok"\n'
    )
    parsed = parse_workflow_text(src, path=".github/workflows/fixed.yml")
    assert parsed.diagnostics == []
    assert parsed.data is not None


def test_issue_90_mapping_run_value_flagged() -> None:
    src = (
        "name: MapRun\n"
        "on: push\n"
        "jobs:\n"
        "  test:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - run:\n"
        "          echo: ok\n"
    )
    parsed = parse_workflow_text(src, path=".github/workflows/maprun.yml")
    assert any(d.rule_id == "WL002" and d.line == 7 for d in parsed.diagnostics)


def test_duplicate_keys_rejected_with_line() -> None:
    src = (
        "name: Dup\n"
        "on: push\n"
        "jobs:\n"
        "  a:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - run: echo 1\n"
        "  a:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - run: echo 2\n"
    )
    parsed = parse_workflow_text(src, path=".github/workflows/dup.yml")
    assert any(d.rule_id == "WL001" and "duplicate" in d.message.lower() and d.line == 8 for d in parsed.diagnostics)


def test_duplicate_quoted_and_unquoted_on_key_rejected() -> None:
    src = "name: DupOn\non: push\n'on': pull_request\njobs:\n  a:\n    runs-on: ubuntu-latest\n"
    parsed = parse_workflow_text(src, path=".github/workflows/dupon.yml")
    assert any(d.rule_id == "WL001" and "duplicate" in d.message.lower() and d.line == 3 for d in parsed.diagnostics)


def test_alias_blowup_billion_laughs_rejected() -> None:
    lines = ["name: Bomb", "on: push", "x-a: &a [1, 2]"]
    prev = "a"
    for idx in range(1, 14):
        cur = f"a{idx}"
        lines.append(f"x-{cur}: &{cur} [*{prev}, *{prev}, *{prev}]")
        prev = cur
    lines.append("jobs:")
    lines.append("  j:")
    lines.append("    runs-on: ubuntu-latest")
    parsed = parse_workflow_text("\n".join(lines) + "\n", path="bomb.yml")
    assert any(d.rule_id == "WL001" and "alias" in d.message.lower() for d in parsed.diagnostics)


def test_non_mapping_top_level_and_missing_empty_jobs_and_non_mapping_job() -> None:
    assert any(d.rule_id == "WL003" for d in parse_workflow_text("- item1\n- item2\n", "list.yml").diagnostics)
    assert any(d.rule_id == "WL003" for d in parse_workflow_text("", "empty.yml").diagnostics)
    assert any(d.rule_id == "WL003" for d in parse_workflow_text("name: NoJobs\non: push\n", "nojobs.yml").diagnostics)
    assert any(
        d.rule_id == "WL003" for d in parse_workflow_text("name: EmptyJobs\non: push\njobs: {}\n", "ej.yml").diagnostics
    )
    non_map_job = "name: BadJob\non: push\njobs:\n  bad: not-a-mapping\n"
    diags = parse_workflow_text(non_map_job, "badjob.yml").diagnostics
    assert any(d.rule_id == "WL003" and d.line == 4 for d in diags)


def test_oversized_file_rejected(tmp_path: Path) -> None:
    big = tmp_path / "big.yml"
    big.write_text("#" * (MAX_FILE_BYTES + 10), encoding="utf-8")
    parsed = parse_workflow_file(big, path="big.yml")
    assert parsed.data is None
    assert any(d.rule_id == "WL001" and "size" in d.message.lower() for d in parsed.diagnostics)


def test_unreadable_and_invalid_utf8_workflow_file_returns_wl001(tmp_path: Path) -> None:
    bad_utf8 = tmp_path / "bad_utf8.yml"
    bad_utf8.write_bytes(b"\xff\xfe\x00invalid")
    parsed_utf8 = parse_workflow_file(bad_utf8, path="bad_utf8.yml")
    assert parsed_utf8.data is None
    assert any(d.rule_id == "WL001" and d.severity == "error" for d in parsed_utf8.diagnostics)

    missing = tmp_path / "missing.yml"
    parsed_missing = parse_workflow_file(missing, path="missing.yml")
    assert parsed_missing.data is None
    assert any(d.rule_id == "WL001" and d.severity == "error" for d in parsed_missing.diagnostics)


def test_yaml_syntax_error_reported() -> None:
    parsed = parse_workflow_text("jobs:\n  a: [unclosed\n", path="syntax.yml")
    assert parsed.data is None
    assert any(d.rule_id == "WL001" for d in parsed.diagnostics)


def test_merge_key_expansion_blowup_rejected() -> None:
    lines = ["name: MergeBomb", "on: push", "x-base: &b"]
    for i in range(60):
        lines.append(f"  k{i}: v{i}")
    lines.append("jobs:")
    for j in range(40):
        lines.append(f"  j{j}:")
        lines.append("    runs-on: ubuntu-latest")
        lines.append("    env:")
        lines.append("      <<: *b")
    parsed = parse_workflow_text("\n".join(lines) + "\n", path="mergebomb.yml")
    assert any(
        d.rule_id == "WL001" and ("alias" in d.message.lower() or "expansion" in d.message.lower())
        for d in parsed.diagnostics
    )


def test_merge_key_override_is_not_duplicate_key() -> None:
    src = (
        "name: MergeOverride\n"
        "on: push\n"
        "x-base: &base\n"
        "  timeout-minutes: 5\n"
        "  runs-on: ubuntu-latest\n"
        "jobs:\n"
        "  build:\n"
        "    <<: *base\n"
        "    timeout-minutes: 15\n"
        "    steps:\n"
        "      - run: echo ok\n"
    )
    parsed = parse_workflow_text(src, path=".github/workflows/merge.yml")
    assert parsed.diagnostics == []
    assert parsed.data is not None
    assert parsed.data["jobs"]["build"]["timeout-minutes"] == 15


def test_issue_90_ignores_inline_comment_and_unrelated_run_line() -> None:
    src = (
        "name: CommentOk\n"
        "on: push\n"
        "jobs:\n"
        "  build:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - run: echo ok # note: harmless\n"
        "      - env: [unclosed\n"
    )
    parsed = parse_workflow_text(src, path=".github/workflows/comment.yml")
    assert any(d.rule_id == "WL001" for d in parsed.diagnostics)
    assert not any(d.rule_id == "WL002" for d in parsed.diagnostics)


def test_multiple_merges_under_cap_not_double_counted() -> None:
    lines = ["name: MultiMerge", "on: push"]
    # Three anchors of 500 keys each = 1500 total (< MAX_MERGED_KEYS=2000).
    # Previously double-counting len(merge) tallied 500 + 1000 + 1500 = 3000 (> 2000).
    for idx, prefix in enumerate(("a", "b", "c")):
        lines.append(f"x-{prefix}: &{prefix}")
        for k in range(500):
            lines.append(f"  {prefix}{k}: v{idx}_{k}")
    lines.extend(
        [
            "jobs:",
            "  j:",
            "    runs-on: ubuntu-latest",
            "    env:",
            "      <<: *a",
            "      <<: *b",
            "      <<: *c",
            "    steps:",
            "      - run: echo ok",
        ]
    )
    parsed = parse_workflow_text("\n".join(lines) + "\n", path=".github/workflows/multimerge.yml")
    assert not any(d.rule_id == "WL001" for d in parsed.diagnostics)
    assert parsed.data is not None
    assert len(parsed.data["jobs"]["j"]["env"]) == 1500


def test_extract_unquoted_run_scalar_edge_cases() -> None:
    from parser import _extract_unquoted_run_scalar

    assert _extract_unquoted_run_scalar("      - run: echo a: b") == "echo a: b"
    assert _extract_unquoted_run_scalar("\t-\trun:\techo a: b") == "echo a: b"
    assert _extract_unquoted_run_scalar("        run: echo status: ok") == "echo status: ok"
    assert _extract_unquoted_run_scalar("      -run: echo a: b") is None
    assert _extract_unquoted_run_scalar("      run:echo a: b") is None
    assert _extract_unquoted_run_scalar("      run: ") is None
    assert _extract_unquoted_run_scalar("      run: | echo a: b") is None
    assert _extract_unquoted_run_scalar("      run: > echo a: b") is None
    assert _extract_unquoted_run_scalar("      run: 'echo a: b'") is None
    assert _extract_unquoted_run_scalar('      run: "echo a: b"') is None
    assert _extract_unquoted_run_scalar("      name: echo a: b") is None
