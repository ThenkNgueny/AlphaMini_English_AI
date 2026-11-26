"""Project venv path guard — Phase 11.

Root cause
----------
Hermes Agent exports ``PYTHONPATH`` pointing at the agent's own site-packages,
which leaks into every Python subprocess launched from this shell (including
the project ``.venv`` interpreter). The result: ``sys.path`` resolves
``fastapi``, ``pydantic``, ``PIL``, ... from the agent venv first, breaking
project imports.

This helper MUST be called at the top of every entry point that lives under
``src/web/`` so that ``.venv/Lib/site-packages`` is searched **before** the
PYTHONPATH-injected paths.
"""
from __future__ import annotations

import sys
from pathlib import Path


def fix() -> None:
    """Insert project ``.venv/Lib/site-packages`` at ``sys.path[0]``.

    Idempotent — safe to call multiple times.
    """
    venv_sp = Path(__file__).resolve().parents[2] / ".venv" / "Lib" / "site-packages"
    if not venv_sp.is_dir():
        return  # project not running inside its own venv — nothing to fix
    sp_str = str(venv_sp)
    if sp_str in sys.path:
        # already present — move to front
        try:
            sys.path.remove(sp_str)
        except ValueError:
            pass
    sys.path.insert(0, sp_str)


# Run on import so callers can simply do ``from src.web._path import fix; fix()``
# or just ``import src.web._path`` and trust the side effect.
fix()
