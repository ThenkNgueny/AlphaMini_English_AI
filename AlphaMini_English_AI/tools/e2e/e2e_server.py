"""Isolated HTTP server for the AlphaMini HTTP E2E audit.

Everything the test touches is redirected away from the production tree:

* the server runs with a **temp** working directory, so every path the
  ingest runner derives from ``Path.cwd()`` (canonical root, working
  root, datasets root) lands inside the temp tree;
* the upload store and the SQLite job DB are redirected to the temp tree
  as well — both are module-level constants in the project;
* the Fuseki client is pinned to an **isolated dataset**, so the test
  publishes into its own container.  The production dataset is only ever
  *read*, to prove it is unchanged.

The production tree is therefore never written to by this server.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

#: Project root, derived from this file's location
#: (``<project>/tools/e2e/e2e_server.py`` -> ``<project>``).
PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

#: The isolated root.  ``E2E_ROOT`` is set by the runner before the
#: server process starts; the server chdir()s into it.
ROOT = Path(os.environ["E2E_ROOT"])
ROOT.mkdir(parents=True, exist_ok=True)
os.chdir(ROOT)

ISOLATED_DATASET = os.environ.get("FUSEKI_DATASET", "AlphaminiE2E")
os.environ["FUSEKI_BASE_URL"] = os.environ.get(
    "FUSEKI_BASE_URL", "http://localhost:3030"
)
os.environ["FUSEKI_DATASET"] = ISOLATED_DATASET

from src.web import db as webdb  # noqa: E402
from src.web import upload_store  # noqa: E402

# --- redirect the production-rooted constants into the temp tree -------
webdb.DEFAULT_DB_PATH = ROOT / "data" / "web" / "app.db"
webdb.DEFAULT_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
upload_store.UPLOAD_ROOT = ROOT / "data" / "web" / "uploads"
upload_store.UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)

# --- pin every Fuseki client to the isolated dataset ------------------
from src.kb import fuseki_client as _fc  # noqa: E402
from src.kb import sync_service as _sync  # noqa: E402
from src.kb import query_engine as _qe  # noqa: E402
from src.question_answering import service as _qa  # noqa: E402
from src.web import routes_chat as _chat  # noqa: E402

_RealFusekiClient = _fc.FusekiClient


def _isolated_client(*args, **kwargs):
    kwargs.setdefault("dataset", ISOLATED_DATASET)
    return _RealFusekiClient(*args, **kwargs)


_fc.FusekiClient = _isolated_client
_sync.FusekiClient = _isolated_client
_qe.FusekiClient = _isolated_client
_qa.FusekiClient = _isolated_client

from src.web.app import create_app  # noqa: E402

app = create_app()
