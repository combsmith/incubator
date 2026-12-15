#!/usr/bin/env bats
# Regression guard for the org agent-pointer standard (combsmith/.github
# standards/agent-standards.md): CLAUDE.md and GEMINI.md are exactly the one
# line `@AGENTS.md`, and .github/copilot-instructions.md is the short pointer
# stub, so every agent harness reads the same AGENTS.md.

setup() {
  ROOT="${BATS_TEST_DIRNAME}/.."
}

@test "CLAUDE.md is exactly the @AGENTS.md pointer" {
  [ "$(od -An -c "$ROOT/CLAUDE.md" | tr -s ' ' | tr -d '\n')" = " @ A G E N T S . m d \n" ]
}

@test "GEMINI.md is exactly the @AGENTS.md pointer" {
  [ "$(od -An -c "$ROOT/GEMINI.md" | tr -s ' ' | tr -d '\n')" = " @ A G E N T S . m d \n" ]
}

@test "copilot-instructions.md is the pointer stub (under 2 KB, points to AGENTS.md)" {
  local f="$ROOT/.github/copilot-instructions.md"
  [ -f "$f" ]
  [ "$(wc -c < "$f")" -lt 2048 ]
  grep -qF '[`AGENTS.md`](../AGENTS.md)' "$f"
  grep -qF 'Do not add rules to this file.' "$f"
}

@test "AGENTS.md stays under 16 KB and links the moved agent context doc" {
  [ "$(wc -c < "$ROOT/AGENTS.md")" -lt 16384 ]
  grep -qF '(docs/agent-context.md)' "$ROOT/AGENTS.md"
  [ -f "$ROOT/docs/agent-context.md" ]
}
