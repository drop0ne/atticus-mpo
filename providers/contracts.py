"""
providers/contracts.py
──────────────────────
Re-export shim for backward compatibility.

Canonical definitions now live in core/provider_contract.py.
This module re-exports TaskPacket and ProviderResult so existing
import sites continue to work.

ProviderFeatures and ModelProfile have been removed —
ProviderProfile in core/provider_contract.py is the canonical
replacement.

Provider Contract Unification Sprint.
"""
from core.provider_contract import ProviderResult, TaskPacket

__all__ = ["TaskPacket", "ProviderResult"]
