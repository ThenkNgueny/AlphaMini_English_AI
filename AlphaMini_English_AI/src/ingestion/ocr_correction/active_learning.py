"""Compatibility import; runtime source selection lives in src.data_source."""
from src.data_source import ROOT, BASE, active_root

__all__ = ["ROOT", "BASE", "active_root"]
