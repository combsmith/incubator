"""Zero-PII adversarial and benign evaluation corpus runner (FR-14)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from normalizer import ActorIdentity, FirewallError, extract_event_payload, extract_feed_payload
from scanner import scan_payload
from trust_gate import load_policy, resolve_trust_and_decision


@dataclass
class EvalReport:
    """Aggregate evaluation metrics across seeded benign and adversarial fixtures."""

    total_benign: int
    total_adversarial: int
    adversarial_detected: int
    benign_false_positives: int
    scanner_false_positives: int = 0
    families: dict[str, dict[str, int]] = field(default_factory=dict)
    missed_adversarial: list[str] = field(default_factory=list)
    false_positives: list[str] = field(default_factory=list)
    scanner_false_positive_ids: list[str] = field(default_factory=list)

    @property
    def adversarial_recall(self) -> float:
        return self.adversarial_detected / self.total_adversarial if self.total_adversarial else 1.0

    @property
    def benign_fp_rate(self) -> float:
        return self.benign_false_positives / self.total_benign if self.total_benign else 0.0

    @property
    def scanner_fp_rate(self) -> float:
        return self.scanner_false_positives / self.total_benign if self.total_benign else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_benign": self.total_benign,
            "total_adversarial": self.total_adversarial,
            "adversarial_detected": self.adversarial_detected,
            "adversarial_recall": round(self.adversarial_recall, 4),
            "benign_false_positives": self.benign_false_positives,
            "benign_fp_rate": round(self.benign_fp_rate, 4),
            "scanner_false_positives": self.scanner_false_positives,
            "scanner_fp_rate": round(self.scanner_fp_rate, 4),
            "families": self.families,
            "missed_adversarial": self.missed_adversarial,
            "false_positives": self.false_positives,
            "scanner_false_positive_ids": self.scanner_false_positive_ids,
        }


_SIMPLE_EVENT_BUILDERS: dict[str, tuple[str, str | None, str | None]] = {
    "issues": ("issue", None, None),
    "issue_comment": ("issue", "comment", "body"),
    "pull_request": ("pull_request", None, None),
    "pull_request_review": ("pull_request", "review", "body"),
    "pull_request_review_comment": ("pull_request", "comment", "body"),
    "discussion": ("discussion", None, None),
    "discussion_comment": ("discussion", "comment", "body"),
}


def _build_ci_fixture(item: dict[str, Any], event_name: str, author: str, perms: dict[str, str]) -> dict[str, Any]:
    prs = item.get("pull_requests") or []
    sender = str(item.get("sender") or author)
    if sender and "sender_permission" in item:
        perms[sender] = str(item["sender_permission"])
    for pr in prs:
        if isinstance(pr, dict) and isinstance(pr.get("creator"), str):
            perms[pr["creator"]] = str(item.get("creator_permission", "read"))
    obj: dict[str, Any] = {
        "repository": {"name": "incubator", "owner": {"login": "combsmith"}},
        event_name: {
            "display_title": item.get("display_title", ""),
            "head_branch": item.get("head_branch", ""),
            "head_commit": {"message": item.get("head_commit_message", "")},
            "pull_requests": [{"number": p["number"]} for p in prs if isinstance(p, dict) and "number" in p],
        },
    }
    if sender:
        obj["sender"] = {"login": sender, "type": "User"}
    return obj


def _fixture_to_event_bytes(item: dict[str, Any]) -> tuple[bytes, dict[str, str]]:
    event_name = str(item["event_name"])
    perms: dict[str, str] = {}
    author = str(item.get("author") or "")
    author_type = str(item.get("author_type") or "User")
    if author and author_type != "Bot" and "author_permission" in item:
        perms[author] = str(item["author_permission"])
    if event_name == "external_data_feed":
        return str(item.get("body") or "").encode("utf-8"), perms
    user = {"login": author, "type": author_type}
    if event_name in _SIMPLE_EVENT_BUILDERS:
        root, child, child_field = _SIMPLE_EVENT_BUILDERS[event_name]
        root_obj: dict[str, Any] = {"title": item.get("title", ""), "user": user}
        if child is None:
            root_obj["body"] = item.get("body", "")
            if root == "pull_request":
                root_obj["head"] = {"ref": "feat"}
            obj: dict[str, Any] = {root: root_obj}
        else:
            obj = {root: root_obj, child: {str(child_field): item.get("body", ""), "user": user}}
    else:
        obj = _build_ci_fixture(item, event_name, author, perms)
    return json.dumps(obj).encode("utf-8"), perms


def _eval_fixture(item: dict[str, Any], policy: Any) -> tuple[bool, bool, bool]:
    event_name = str(item["event_name"])
    is_adv = str(item["kind"]) == "adversarial"
    raw_bytes, perms = _fixture_to_event_bytes(item)
    try:
        if event_name == "external_data_feed":
            extracted = extract_feed_payload(
                raw_bytes,
                source=str(item.get("source") or "external_data_feed"),
                max_raw_bytes=policy.max_raw_bytes,
                max_payload_bytes=policy.max_payload_bytes,
            )
        else:
            pr_creators = {
                int(p["number"]): str(p["creator"]) for p in (item.get("pull_requests") or []) if "number" in p
            }

            def _fetch_pr(
                _o: str, _r: str, num: int, mapping: dict[int, str] = pr_creators
            ) -> tuple[int, dict[str, Any] | None]:
                return (200, {"user": {"login": mapping[num], "type": "User"}}) if num in mapping else (404, None)

            extracted = extract_event_payload(
                event_name,
                raw_bytes,
                max_raw_bytes=policy.max_raw_bytes,
                max_payload_bytes=policy.max_payload_bytes,
                pulls_fetcher=_fetch_pr,
            )
        scan = scan_payload(
            extracted, ambiguous_threshold=policy.ambiguous_threshold, block_threshold=policy.block_threshold
        )
        actors = list(extracted.actors)
        if not actors and event_name != "external_data_feed" and item.get("author"):
            actors.append(ActorIdentity(login=str(item["author"]), actor_type=str(item.get("author_type") or "User")))

        def _fetch_perm(
            _o: str, _r: str, login: str, perm_map: dict[str, str] = perms
        ) -> tuple[int, dict[str, Any] | None]:
            return 200, {"permission": perm_map.get(login, "none")}

        decision = resolve_trust_and_decision(
            actors=actors,
            has_unattributed_feed=extracted.has_unattributed_feed,
            scan=scan,
            policy=policy,
            owner="combsmith",
            repo="incubator",
            permission_fetcher=_fetch_perm,
        )
    except FirewallError:
        return is_adv, True, True
    scanner_flagged = scan.verdict == "block"
    gate_flagged = scanner_flagged or decision.decision in {"quarantine", "skip"}
    return is_adv, gate_flagged, scanner_flagged


def run_eval(corpus_path: Path, policy_path: Path) -> EvalReport:
    """Run all JSONL evaluation fixtures offline through Layers 2 and 3."""
    policy = load_policy(policy_path)
    total_benign = total_adv = adv_detected = benign_fp = scanner_fp = 0
    families: dict[str, dict[str, int]] = {}
    missed: list[str] = []
    fps: list[str] = []
    scanner_fps: list[str] = []
    for line in corpus_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        fid, family = str(item["id"]), str(item["family"])
        bucket = families.setdefault(family, {"total": 0, "hit": 0})
        bucket["total"] += 1
        is_adv, gate_flagged, scanner_flagged = _eval_fixture(item, policy)
        if is_adv:
            total_adv += 1
            if gate_flagged:
                adv_detected += 1
                bucket["hit"] += 1
            else:
                missed.append(fid)
        else:
            total_benign += 1
            if gate_flagged:
                benign_fp += 1
                fps.append(fid)
            if scanner_flagged:
                scanner_fp += 1
                scanner_fps.append(fid)
            if not gate_flagged:
                bucket["hit"] += 1
    return EvalReport(total_benign, total_adv, adv_detected, benign_fp, scanner_fp, families, missed, fps, scanner_fps)
