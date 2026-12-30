"""Specialist brains of X.Art Shad (all offline).

  * Sentinel  — Account & Message Intelligence (scans, delivery truth, recipients)
  * Insight   — Account Analytics Intelligence (real numbers, no fabrication)
  * Guardian  — Shad Platform Intelligence & Policy (knowledge base, limits, errors)

Art (the Mother AI orchestrator in ``xart.ai``) is the only caller of these
brains and the only component allowed to act on their findings.
"""
from .sentinel import Sentinel
from .insight import Insight
from .guardian import Guardian

__all__ = ["Sentinel", "Insight", "Guardian"]
