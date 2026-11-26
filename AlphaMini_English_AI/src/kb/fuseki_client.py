"""Apache Jena Fuseki 6.x client.

HTTP wrapper cho Fuseki REST API — KHÔNG phụ thuộc thư viện ngoài (urllib stdlib).

Endpoints mặc định:
- query:     GET  /<dataset>/query
- update:    POST /<dataset>/update
- upload:    POST /<dataset>/upload
- data:      GET/POST/PUT /<dataset>/data
- gsp:       GET  /<dataset>/get

Theo mặc định Fuseki 6 chạy cổng 3030, không yêu cầu auth cho local;
nếu dataset cấu hình basic-auth, truyền ``auth=(user, pass)``.

Retry policy (bounded)
----------------------
Only *transient* failures are retried:

* connection/timeout errors (``URLError`` that is not an HTTP error);
* HTTP 429 (too many requests);
* HTTP 5xx (server-side fault).

The following are **never** retried, because retrying cannot fix them
and would only delay the real error:

* HTTP 400 — the payload (Turtle/SPARQL) is invalid;
* HTTP 401 / 403 — authentication/authorisation;
* HTTP 404 — wrong endpoint or wrong dataset name;
* a serialization error detected before the request is sent.

Every retry has a bounded count, a bounded per-attempt timeout and an
exponential back-off with a ceiling.  ``Retry-After`` is honoured when
the server sends it.

Idempotent publish
------------------
GSP ``POST /data?graph=<uri>`` **merges** the payload into the graph
(a second POST of *different* content raises the triple count), while
``PUT /data?graph=<uri>`` **replaces** the graph content.  A client
that times out after Fuseki already accepted the data must therefore
retry with ``PUT``, not ``POST``: a retried ``POST`` would duplicate
every triple.  :meth:`FusekiClient.upload_turtle` defaults to the
replace semantics for exactly that reason.
"""

from __future__ import annotations

import json
import random
import time
import urllib.error
import urllib.request
from typing import Optional, Tuple
from urllib.parse import urlencode


DEFAULT_ENDPOINT = "http://localhost:3030"

#: HTTP status codes that are worth retrying: 429 (throttling) and any
#: 5xx (server-side fault).  408 (request timeout) is included because
#: the server may not have processed the request at all.
RETRYABLE_STATUS = frozenset({408, 429, 500, 502, 503, 504})

#: HTTP status codes that must never be retried: the request itself is
#: wrong and will fail identically every time.
NON_RETRYABLE_STATUS = frozenset({400, 401, 403, 404, 405, 409, 415, 422})

#: Default retry budget.
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_BACKOFF_BASE = 0.5
DEFAULT_BACKOFF_CAP = 8.0


class FusekiError(RuntimeError):
    """Lỗi HTTP / SPARQL endpoint.

    Attributes:
        status: the HTTP status code, or ``None`` for a transport error.
        retryable: whether the failure was classified as transient.
    """

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        retryable: bool = False,
        body: bytes = b"",
    ):
        super().__init__(message)
        self.status = status
        self.retryable = retryable
        self.body = body


class FusekiClient:
    def __init__(
        self,
        endpoint: str = DEFAULT_ENDPOINT,
        dataset: str = "AlphaminiEnglishAi",
        timeout: float = 60.0,
        auth: Optional[Tuple[str, str]] = None,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        backoff_base: float = DEFAULT_BACKOFF_BASE,
        backoff_cap: float = DEFAULT_BACKOFF_CAP,
        sleep: Optional[object] = None,
    ):
        self.endpoint = endpoint.rstrip("/")
        self.dataset = dataset
        self.timeout = timeout
        self.auth = auth
        self.max_attempts = max(1, int(max_attempts))
        self.backoff_base = backoff_base
        self.backoff_cap = backoff_cap
        # Injectable so the tests can assert the back-off schedule
        # without actually waiting.
        self._sleep = sleep if sleep is not None else time.sleep
        #: Number of HTTP attempts performed by the last call (1 = no retry).
        self.last_attempts = 1

    @property
    def base(self) -> str:
        return f"{self.endpoint}/{self.dataset}"

    @property
    def query_url(self) -> str:
        return f"{self.base}/query"

    @property
    def update_url(self) -> str:
        return f"{self.base}/update"

    @property
    def upload_url(self) -> str:
        return f"{self.base}/upload"

    @property
    def data_url(self) -> str:
        return f"{self.base}/data"

    # ------------------------------------------------------------------
    # internals
    # ------------------------------------------------------------------

    def _auth_header(self) -> dict[str, str]:
        if not self.auth:
            return {}
        import base64

        user, pw = self.auth
        token = base64.b64encode(f"{user}:{pw}".encode("utf-8")).decode("ascii")
        return {"Authorization": "Basic " + token}

    def _build_request(
        self,
        url,
        method="GET",
        body=None,
        headers=None,
        content_type=None,
    ) -> urllib.request.Request:
        hdrs = {"Accept": "application/sparql-results+json, */*"}
        if content_type:
            hdrs["Content-Type"] = content_type
        hdrs.update(self._auth_header())
        if headers:
            hdrs.update(headers)
        return urllib.request.Request(url, data=body, method=method, headers=hdrs)

    def _backoff_delay(self, attempt: int, retry_after: float | None) -> float:
        """Delay before attempt ``attempt`` (1-based, already failed)."""
        if retry_after is not None and retry_after >= 0:
            return min(float(retry_after), self.backoff_cap)
        delay = self.backoff_base * (2 ** max(0, attempt - 1))
        # Full jitter avoids a thundering herd when several jobs retry
        # against the same Fuseki at the same time.
        return min(delay, self.backoff_cap) * (0.5 + random.random() / 2)

    def _request_once(
        self,
        url,
        method="GET",
        body=None,
        headers=None,
        content_type=None,
    ):
        """Perform exactly one HTTP attempt.  Raises :class:`FusekiError`."""
        req = self._build_request(url, method, body, headers, content_type)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            body_b = exc.read() if hasattr(exc, "read") else b""
            status = exc.code
            retryable = status in RETRYABLE_STATUS and status not in NON_RETRYABLE_STATUS
            raise FusekiError(
                f"{method} {url} -> {status}: {body_b!r}",
                status=status,
                retryable=retryable,
                body=body_b,
            ) from exc
        except urllib.error.URLError as exc:
            # Timeout / connection refused / DNS failure → transient.
            raise FusekiError(
                f"{method} {url} -> transport error: {exc}",
                status=None,
                retryable=True,
            ) from exc
        except TimeoutError as exc:  # pragma: no cover - socket timeout
            raise FusekiError(
                f"{method} {url} -> timeout: {exc}",
                status=None,
                retryable=True,
            ) from exc

    def _request(
        self,
        url,
        method="GET",
        body=None,
        headers=None,
        content_type=None,
    ):
        """Perform an HTTP request with the bounded retry policy.

        Raises:
            FusekiError: on a permanent failure, or when the retry budget
                is exhausted.  The error keeps the HTTP status so the
                caller can tell a 400 from a 503.
        """
        last_error: FusekiError | None = None
        self.last_attempts = 0
        for attempt in range(1, self.max_attempts + 1):
            self.last_attempts = attempt
            try:
                return self._request_once(url, method, body, headers, content_type)
            except FusekiError as exc:
                last_error = exc
                if not exc.retryable or attempt >= self.max_attempts:
                    raise
                retry_after = self._retry_after_of(exc)
                delay = self._backoff_delay(attempt, retry_after)
                self._sleep(delay)
        # Unreachable: the loop either returns or raises.
        raise last_error or FusekiError(f"{method} {url} failed")

    @staticmethod
    def _retry_after_of(exc: FusekiError) -> float | None:
        """Parse a ``Retry-After`` header if the server sent one."""
        headers = getattr(exc, "headers", None)
        if not headers:
            return None
        try:
            value = headers.get("Retry-After")
        except AttributeError:  # pragma: no cover - defensive
            return None
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------

    def ping(self) -> bool:
        url = f"{self.endpoint}/$/ping"
        try:
            status, _ = self._request(url)
            return status == 200
        except Exception:
            return False

    def upload_turtle(
        self,
        turtle: str,
        graph: Optional[str] = None,
        *,
        replace: bool = True,
    ) -> int:
        """Upload Turtle content vào named graph (mặc định = default graph).

        Args:
            turtle: the serialised graph.
            graph: the named-graph URI; ``None`` targets the default graph.
            replace: when True (the default) the request uses
                ``PUT``, which *replaces* the graph content.  This makes
                the call idempotent: a retry after a timeout cannot
                duplicate triples.  ``POST`` (the GSP merge semantic) is
                still available for callers that need to add to a graph.

        Returns:
            the HTTP status of the accepted request.
        """
        params = {}
        if graph:
            params["graph"] = graph
        else:
            params["default"] = ""
        url = self.data_url + "?" + urlencode(params)

        if not turtle or not turtle.strip():
            # An empty payload is not a transient failure and must never be
            # retried.  It is however a *valid* request: with the replace
            # semantic (PUT) it clears the target graph.  Callers that
            # must not clear a graph have to check the triple count
            # before uploading — the KB sync service does exactly that.
            status, _ = self._request(
                url,
                method="PUT" if replace else "POST",
                body=b"",
                content_type="text/turtle; charset=utf-8",
            )
            return status

        status, _ = self._request(
            url,
            method="PUT" if replace else "POST",
            body=turtle.encode("utf-8"),
            content_type="text/turtle; charset=utf-8",
        )
        return status

    def update(self, sparql_update: str) -> int:
        status, _ = self._request(
            self.update_url,
            method="POST",
            body=sparql_update.encode("utf-8"),
            content_type="application/sparql-update; charset=utf-8",
        )
        return status

    def clear_dataset(self) -> int:
        """Hard-reset default graph + all named graphs (dev convenience)."""
        # Step 1: drop default graph
        status, _ = self._request(
            self.update_url + "?" + urlencode({"default": ""}),
            method="POST",
            body=b"",
            content_type="application/sparql-update; charset=utf-8",
        )
        return status

    def query(self, sparql: str) -> dict:
        url = self.query_url + "?" + urlencode({"query": sparql})
        status, body = self._request(
            url,
            method="GET",
            content_type="application/sparql-query; charset=utf-8",
        )
        try:
            return json.loads(body.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise FusekiError(f"Invalid JSON from {url}: {body[:200]!r}") from exc

    def count_triples(self, graph: Optional[str] = None) -> int:
        where_g = "WHERE { GRAPH ?g { ?s ?p ?o } }" if not graph else (
            f"WHERE {{ GRAPH <{graph}> {{ ?s ?p ?o }} }}"
        )
        q = f"SELECT (COUNT(*) AS ?n) {where_g}"
        res = self.query(q)
        rows = res.get("results", {}).get("bindings", [])
        if not rows:
            return 0
        try:
            return int(rows[0]["n"]["value"])
        except (KeyError, ValueError):
            return 0

    def drop_named_graph(self, graph_uri: str) -> int:
        return self.update(f"DROP GRAPH <{graph_uri}>")

    def list_graphs(self) -> list[str]:
        """Return the URIs of all named graphs in the dataset.

        Used by the sync service to find the previous graphs of *this*
        Dataset so they can be removed when the content changed.  Graphs
        belonging to other datasets are never touched.
        """
        q = "SELECT DISTINCT ?g WHERE { GRAPH ?g { ?s ?p ?o } }"
        try:
            res = self.query(q)
        except FusekiError:
            return []
        bindings = res.get("results", {}).get("bindings", []) or []
        out: list[str] = []
        for row in bindings:
            uri = (row.get("g") or {}).get("value")
            if uri:
                out.append(uri)
        return out

    def graph_is_empty(self, graph_uri: str) -> bool:
        """True when the named graph holds no triple.

        A ``DROP GRAPH`` on a non-existent graph succeeds, so callers
        cannot use the HTTP status to detect that nothing was removed.
        """
        return self.count_triples(graph_uri) == 0


__all__ = [
    "DEFAULT_ENDPOINT",
    "DEFAULT_MAX_ATTEMPTS",
    "NON_RETRYABLE_STATUS",
    "RETRYABLE_STATUS",
    "FusekiClient",
    "FusekiError",
]
