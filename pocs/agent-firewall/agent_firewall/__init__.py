"""Thin package shim exposing `python3 -m agent_firewall` without duplicating modules."""

from __future__ import annotations

from cli import main

__all__ = ["main"]
