"""AgentFirewall CLI & composite Action entrypoint (FR-11, FR-12, FR-14)."""

from __future__ import annotations

import argparse
import json
import logging
import os
import secrets
import sys
from datetime import date
from pathlib import Path
from typing import Any

from eval_runner import run_eval
from normalizer import (
    ActorIdentity,
    FirewallError,
    extract_event_payload,
    extract_feed_payload,
    read_bytes_capped,
    sha256_hex,
)
from scanner import ClassifierConfig, ScanResult, apply_classifier, scan_payload
from trust_gate import VALID_MODES, GateDecision, build_quarantine_record, load_policy, resolve_trust_and_decision
from workflow_audit import DEFAULT_AGENT_PATTERNS, audit_workflows

logger = logging.getLogger(__name__)

DEFAULT_POLICY = Path(__file__).resolve().parent / "policy.default.yml"
DEFAULT_CORPUS = Path(__file__).resolve().parent / "corpus" / "fixtures.jsonl"


def _write_github_output(outputs: dict[str, str], target: Path | None = None) -> None:
    path = target or (Path(os.environ["GITHUB_OUTPUT"]) if os.environ.get("GITHUB_OUTPUT") else None)
    if path is None:
        return
    with path.open("a", encoding="utf-8") as fh:
        for key, val in outputs.items():
            delim = f"EOF_{secrets.token_hex(8)}"
            fh.write(f"{key}<<{delim}\n{val}\n{delim}\n")


def _write_step_summary(rec: dict[str, Any]) -> None:
    if not (summary_env := os.environ.get("GITHUB_STEP_SUMMARY")):
        return
    body = (
        f"### AgentFirewall Report\n"
        f"- **Decision:** `{rec['decision']}` (`mode: {rec['mode']}`)\n"
        f"- **Trust tier:** `{rec['trust_tier']}`\n"
        f"- **Score / Verdict:** `{rec['score']}` / `{rec['verdict']}`\n"
        f"- **Error class:** `{rec['error_class']}`\n"
        f"- **Rule IDs:** `{', '.join(rec['rule_ids']) or 'none'}`\n"
        f"- **Raw SHA-256:** `{rec['raw_sha256']}`\n"
    )
    with Path(summary_env).open("a", encoding="utf-8") as fh:
        fh.write(body)


def _refuse_symlink(path: Path) -> None:
    if path.is_symlink():
        raise FirewallError("symlink_refused", f"Refusing symlink path: {path}")


def _safe_unlink(path: Path | None) -> None:
    if path is None:
        return
    _refuse_symlink(path)
    if path.exists():
        path.unlink()


def _safe_write_text(path: Path, content: str) -> None:
    _refuse_symlink(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    path.write_text(content, encoding="utf-8")


def _write_json(path: Path | None, data: dict[str, Any]) -> bool:
    if path is None:
        return True
    if path.is_symlink():
        logger.error("Refusing to write JSON report through symlink: %s", path)
        return False
    _safe_write_text(path, json.dumps(data, indent=2, sort_keys=True) + "\n")
    return True


def _split_repo(slug: str) -> tuple[str, str]:
    if "/" not in slug:
        raise FirewallError("invalid_schema", f"Expected owner/repo slug, got {slug!r}")
    owner, repo = slug.split("/", 1)
    return owner, repo


def _finalize(
    rec: dict[str, Any], report_path: Path | None, sanitized_path: Path | None, gh_output: Path | None
) -> int:
    wrote_report = _write_json(report_path, rec)
    _write_step_summary(rec)
    _write_github_output(
        {
            "decision": str(rec["decision"]),
            "trust_tier": str(rec["trust_tier"]),
            "score": str(rec["score"]),
            "sanitized_path": str(sanitized_path) if sanitized_path else "",
            "report_path": str(report_path) if report_path and wrote_report else "",
        },
        target=gh_output,
    )
    print(json.dumps(rec, sort_keys=True))
    flagged = rec["decision"] in {"quarantine", "skip"} or rec["error_class"] != "none" or not wrote_report
    if rec["mode"] == "audit":
        if flagged:
            print(f"::warning title=AgentFirewall (audit)::decision={rec['decision']} error_class={rec['error_class']}")
        return 0
    return 1 if flagged else 0


def _cmd_audit_workflows(args: argparse.Namespace) -> int:
    if args.waivers and os.environ.get("GITHUB_EVENT_NAME") == "pull_request" and not Path(args.waivers).is_absolute():
        print(
            f"::warning title=AgentFirewall::Loading waivers from relative path '{args.waivers}' on pull_request event; pass a waivers file from the trusted base branch."
        )
    patterns = DEFAULT_AGENT_PATTERNS + tuple(args.agent_pattern or ())
    res = audit_workflows(
        Path(args.workflows_dir),
        waivers_path=Path(args.waivers) if args.waivers else None,
        agent_patterns=patterns,
        today=date.fromisoformat(args.today) if args.today else None,
    )
    if args.format == "json":
        print(
            json.dumps(
                {
                    "ok": res.ok,
                    "workflows_scanned": res.workflows_scanned,
                    "waived_count": res.waived_count,
                    "errors": res.errors,
                    "findings": [f.__dict__ for f in res.findings],
                },
                indent=2,
                sort_keys=True,
            )
        )
    else:
        print(f"Scanned {res.workflows_scanned} workflows; waived={res.waived_count}; errors={len(res.errors)}")
        for err in res.errors:
            print(f"ERROR: {err}", file=sys.stderr)
        for f in res.findings:
            tag = f"WAIVED:{f.waiver_id}" if f.waived else f.severity.upper()
            print(f"[{tag}] {f.workflow}:{f.job} {f.rule} — {f.message}")
    return 0 if res.ok else 1


def _resolve_mode(cli_mode: str | None, policy_mode: str) -> str:
    mode = policy_mode if cli_mode is None else cli_mode
    if mode not in VALID_MODES:
        raise FirewallError("invalid_policy", f"Unsupported mode: {mode!r}")
    return mode


def _cmd_scan_payload(args: argparse.Namespace) -> int:
    mode = args.mode if args.mode in VALID_MODES else "enforce"
    run_id = os.environ.get("GITHUB_RUN_ID", "local")
    report_path = Path(args.report_path) if args.report_path else None
    sanitized_path = Path(args.sanitized_path) if args.sanitized_path else None
    gh_output = Path(args.github_output) if args.github_output else None
    raw_hash, rule_ids, trust_tier, score, verdict = "unknown", [], "external_data_feed", 0, "block"
    out_sanitized: Path | None = None
    allow_unlink_sanitized = False
    try:
        for candidate in (args.event, args.feed):
            if (
                sanitized_path is not None
                and candidate
                and candidate != "-"
                and Path(candidate).resolve(strict=False) == sanitized_path.resolve(strict=False)
            ):
                raise FirewallError("invalid_schema", "--sanitized-path must not match input path")
        if sanitized_path is not None:
            _refuse_symlink(sanitized_path)
            allow_unlink_sanitized = True
            _safe_unlink(sanitized_path)
        if bool(args.event) == bool(args.feed):
            raise FirewallError("invalid_schema", "Specify exactly one of --event or --feed")
        policy = load_policy(Path(args.policy))
        mode = _resolve_mode(args.mode, policy.mode)
        max_raw, max_pay = (
            args.max_raw_bytes or policy.max_raw_bytes,
            args.max_payload_bytes or policy.max_payload_bytes,
        )
        repo_slug = args.repo or os.environ.get("GITHUB_REPOSITORY", "")
        expected_owner: str | None = None
        expected_repo: str | None = None
        if repo_slug:
            expected_owner, expected_repo = _split_repo(repo_slug)
        if args.event:
            ev_src = sys.stdin.buffer if args.event == "-" else Path(args.event)
            raw_bytes = read_bytes_capped(ev_src, max_bytes=max_raw)
            raw_hash = sha256_hex(raw_bytes)
            ev_name = args.event_name or os.environ.get("GITHUB_EVENT_NAME", "")
            extracted = extract_event_payload(
                ev_name,
                raw_bytes,
                max_raw_bytes=max_raw,
                max_payload_bytes=max_pay,
                expected_owner=expected_owner,
                expected_repo=expected_repo,
            )
        else:
            src = sys.stdin.buffer if args.feed == "-" else Path(args.feed)
            raw_bytes = read_bytes_capped(src, max_bytes=max_raw)
            raw_hash = sha256_hex(raw_bytes)
            extracted = extract_feed_payload(raw_bytes, max_raw_bytes=max_raw, max_payload_bytes=max_pay)

        scan = scan_payload(
            extracted, ambiguous_threshold=policy.ambiguous_threshold, block_threshold=policy.block_threshold
        )
        score, verdict, rule_ids = scan.score, scan.verdict, scan.rule_ids
        cls_cfg = ClassifierConfig(
            bool(args.classifier_enabled or policy.classifier.enabled),
            args.classifier_key_env or policy.classifier.api_key_env,
            policy.classifier.timeout_seconds,
        )
        cls_text = "\n".join(line for f in extracted.fields for line in (f.normalized_text, *f.hidden_comments))
        scan = apply_classifier(scan, cls_text, cls_cfg)
        score, verdict, rule_ids = scan.score, scan.verdict, scan.rule_ids
        if not repo_slug:
            gate = GateDecision(
                trust_tier="external_data_feed",
                decision="quarantine",
                actor_tiers={},
                verdict=scan.verdict,
                score=scan.score,
                rule_ids=scan.rule_ids,
            )
        else:
            owner, repo = _split_repo(repo_slug)
            gate = resolve_trust_and_decision(
                actors=extracted.actors,
                has_unattributed_feed=extracted.has_unattributed_feed,
                scan=scan,
                policy=policy,
                owner=owner,
                repo=repo,
            )
        if report_path is not None:
            _refuse_symlink(report_path)
        if (
            sanitized_path is not None
            and gate.decision != "skip"
            and (mode == "audit" or gate.decision != "quarantine")
        ):
            _safe_write_text(sanitized_path, "\n\n".join(f.enveloped_text for f in extracted.fields) + "\n")
            out_sanitized = sanitized_path
        elif sanitized_path is not None:
            _safe_unlink(sanitized_path)
        trust_tier = gate.trust_tier
        if gate.decision == "quarantine":
            err_cls = "blocked_payload"
        elif gate.decision == "skip":
            err_cls = "policy_skip"
        else:
            err_cls = "none"
        rec = build_quarantine_record(
            run_id=run_id,
            raw_sha256=raw_hash,
            rule_ids=gate.rule_ids,
            trust_tier=trust_tier,
            decision=gate.decision,
            mode=mode,
            error_class=err_cls,
            score=gate.score,
            verdict=gate.verdict,
        )
    except FirewallError as exc:
        if (
            allow_unlink_sanitized
            and sanitized_path is not None
            and not (mode == "audit" and out_sanitized is not None)
        ):
            try:
                _safe_unlink(sanitized_path)
            except (FirewallError, OSError):
                pass
            out_sanitized = None
        rec = build_quarantine_record(
            run_id=run_id,
            raw_sha256=raw_hash,
            rule_ids=rule_ids,
            trust_tier=trust_tier,
            decision="quarantine",
            mode=mode,
            error_class=exc.error_class,
            score=score,
            verdict=verdict,
        )
    except Exception as exc:
        if (
            allow_unlink_sanitized
            and sanitized_path is not None
            and not (mode == "audit" and out_sanitized is not None)
        ):
            try:
                _safe_unlink(sanitized_path)
            except (FirewallError, OSError):
                pass
            out_sanitized = None
        logger.error("Unexpected error in scan_payload: %s", type(exc).__name__)
        rec = build_quarantine_record(
            run_id=run_id,
            raw_sha256=raw_hash,
            rule_ids=rule_ids,
            trust_tier=trust_tier,
            decision="quarantine",
            mode=mode,
            error_class="scanner_crash",
            score=score,
            verdict=verdict,
        )
    return _finalize(rec, report_path, out_sanitized, gh_output)


def _cmd_check_actor(args: argparse.Namespace) -> int:
    mode = args.mode if args.mode in VALID_MODES else "enforce"
    run_id = os.environ.get("GITHUB_RUN_ID", "local")
    actor_hash = sha256_hex(args.actor.encode("utf-8"))
    try:
        policy = load_policy(Path(args.policy))
        mode = _resolve_mode(args.mode, policy.mode)
        owner, repo = _split_repo(args.repo or os.environ.get("GITHUB_REPOSITORY", ""))
        gate = resolve_trust_and_decision(
            actors=[ActorIdentity(args.actor, args.actor_type, "cli")],
            has_unattributed_feed=False,
            scan=ScanResult(0, [], "allow"),
            policy=policy,
            owner=owner,
            repo=repo,
        )
        if gate.decision == "quarantine":
            err_cls = "untrusted_actor"
        elif gate.decision == "skip":
            err_cls = "policy_skip"
        else:
            err_cls = "none"
        rec = build_quarantine_record(
            run_id=run_id,
            raw_sha256=actor_hash,
            rule_ids=[],
            trust_tier=gate.trust_tier,
            decision=gate.decision,
            mode=mode,
            error_class=err_cls,
            score=0,
            verdict="allow",
        )
    except FirewallError as exc:
        rec = build_quarantine_record(
            run_id=run_id,
            raw_sha256=actor_hash,
            rule_ids=[],
            trust_tier="external_data_feed",
            decision="quarantine",
            mode=mode,
            error_class=exc.error_class,
            score=0,
            verdict="block",
        )
    except Exception as exc:
        logger.error("Unexpected error in check_actor: %s", type(exc).__name__)
        rec = build_quarantine_record(
            run_id=run_id,
            raw_sha256=actor_hash,
            rule_ids=[],
            trust_tier="external_data_feed",
            decision="quarantine",
            mode=mode,
            error_class="scanner_crash",
            score=0,
            verdict="block",
        )
    return _finalize(rec, Path(args.report_path) if args.report_path else None, None, None)


def _cmd_eval(args: argparse.Namespace) -> int:
    report = run_eval(Path(args.corpus), Path(args.policy))
    ok = report.adversarial_recall >= args.min_recall and report.scanner_fp_rate <= args.max_fp
    if args.max_gate_fp is not None:
        ok = ok and report.benign_fp_rate <= args.max_gate_fp
    if args.format == "json":
        print(json.dumps(report.to_dict(), indent=2, sort_keys=True))
    else:
        print(
            f"Eval: benign={report.total_benign} scanner_fp={report.scanner_false_positives} "
            f"(scanner_fp_rate={report.scanner_fp_rate:.2%}) gate_fp={report.benign_false_positives} "
            f"(gate_fp_rate={report.benign_fp_rate:.2%}); adversarial={report.total_adversarial} "
            f"detected={report.adversarial_detected} (recall={report.adversarial_recall:.2%})"
        )
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agent-firewall", description="4-layer CI/CD agent hardening harness.")
    sub = p.add_subparsers(dest="command", required=True)
    pa = sub.add_parser("audit-workflows")
    pa.add_argument("--workflows-dir", default=".github/workflows")
    pa.add_argument("--waivers", default=None)
    pa.add_argument("--today", default=None)
    pa.add_argument("--agent-pattern", action="append", default=[])
    pa.add_argument("--format", choices=["text", "json"], default="text")
    pa.set_defaults(func=_cmd_audit_workflows)
    ps = sub.add_parser("scan-payload")
    for flag in (
        "--event",
        "--event-name",
        "--feed",
        "--repo",
        "--report-path",
        "--sanitized-path",
        "--github-output",
        "--classifier-key-env",
    ):
        ps.add_argument(flag, default=None)
    ps.add_argument("--policy", default=str(DEFAULT_POLICY))
    ps.add_argument("--mode", default=None)
    ps.add_argument("--max-raw-bytes", type=int, default=0)
    ps.add_argument("--max-payload-bytes", type=int, default=0)
    ps.add_argument(
        "--classifier-enabled",
        action="store_true",
        help="Require Layer 4 classifier (callback wired via Python API apply_classifier; CLI fails closed with classifier_unavailable).",
    )
    ps.set_defaults(func=_cmd_scan_payload)
    pc = sub.add_parser("check-actor")
    pc.add_argument("--actor", required=True)
    pc.add_argument("--actor-type", default="User")
    pc.add_argument("--repo", default=None)
    pc.add_argument("--policy", default=str(DEFAULT_POLICY))
    pc.add_argument("--mode", default=None)
    pc.add_argument("--report-path", default=None)
    pc.set_defaults(func=_cmd_check_actor)
    pe = sub.add_parser("eval")
    pe.add_argument("--corpus", default=str(DEFAULT_CORPUS))
    pe.add_argument("--policy", default=str(DEFAULT_POLICY))
    pe.add_argument("--min-recall", type=float, default=0.95)
    pe.add_argument("--max-fp", type=float, default=0.0)
    pe.add_argument("--max-gate-fp", type=float, default=None)
    pe.add_argument("--format", choices=["text", "json"], default="text")
    pe.set_defaults(func=_cmd_eval)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))
