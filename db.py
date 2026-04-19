import os
import sys
import types
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

# Keep cassandra-driver importable on Python 3.12 where asyncore was removed.
if "cassandra.io.asyncorereactor" not in sys.modules:
    _stub = types.ModuleType("cassandra.io.asyncorereactor")

    class _StubAsyncoreConnection:
        """Used only for cassandra-driver module discovery."""

    _stub.AsyncoreConnection = _StubAsyncoreConnection
    sys.modules["cassandra.io.asyncorereactor"] = _stub

from cassandra.auth import PlainTextAuthProvider
from cassandra.cluster import Cluster
from cassandra.io.asyncioreactor import AsyncioConnection as _BaseAsyncioConn
from cassandra.query import dict_factory


class _Py312AsyncioConnection(_BaseAsyncioConn):
    """Fixes `with await lock` behavior in cassandra-driver for Py3.10+."""

    async def _push_msg(self, chunks):
        async with self._write_queue_lock:
            for chunk in chunks:
                self._write_queue.put_nowait(chunk)


AsyncioConnection = _Py312AsyncioConnection

_cluster: Optional[Cluster] = None
_session = None
_keyspace: Optional[str] = None


def _now() -> datetime:
    return datetime.utcnow()


def get_keyspace() -> str:
    return os.getenv("CASSANDRA_KEYSPACE", "b2b_tenders")


def get_cassandra_session():
    global _cluster, _session
    if _session is not None:
        return _session

    contact_points_env = os.getenv("CASSANDRA_CONTACT_POINTS", "127.0.0.1")
    contact_points = [
        h.strip() for h in contact_points_env.split(",") if h.strip()
    ]
    port = int(os.getenv("CASSANDRA_PORT", "9043"))

    username = os.getenv("CASSANDRA_USERNAME")
    password = os.getenv("CASSANDRA_PASSWORD")

    auth_provider = None
    if username and password:
        auth_provider = PlainTextAuthProvider(
            username=username,
            password=password,
        )

    _cluster = Cluster(
        contact_points=contact_points,
        port=port,
        auth_provider=auth_provider,
        connection_class=AsyncioConnection,
    )
    _session = _cluster.connect()
    _session.row_factory = dict_factory
    return _session


def init_db() -> None:
    global _keyspace
    session = get_cassandra_session()
    keyspace = get_keyspace()

    session.execute(
        f"CREATE KEYSPACE IF NOT EXISTS {keyspace} "
        "WITH replication = {'class': 'SimpleStrategy', "
        "'replication_factor': 1}"
    )

    session.set_keyspace(keyspace)
    _keyspace = keyspace

    session.execute(
        """
        CREATE TABLE IF NOT EXISTS users_by_email (
            email text PRIMARY KEY,
            user_id uuid,
            full_name text,
            company_name text,
            role text,
            password_hash text,
            created_at timestamp
        )
        """
    )

    session.execute(
        """
        CREATE TABLE IF NOT EXISTS rfq_by_id (
            rfq_id uuid PRIMARY KEY,
            buyer_id uuid,
            buyer_company text,
            title text,
            description text,
            quantity int,
            deadline timestamp,
            status text,
            created_at timestamp
        )
        """
    )

    session.execute(
        """
        CREATE TABLE IF NOT EXISTS rfqs_by_buyer (
            buyer_id uuid,
            rfq_id uuid,
            title text,
            description text,
            quantity int,
            deadline timestamp,
            status text,
            created_at timestamp,
            PRIMARY KEY ((buyer_id), rfq_id)
        )
        """
    )

    session.execute(
        """
        CREATE TABLE IF NOT EXISTS open_rfqs (
            status text,
            rfq_id uuid,
            buyer_id uuid,
            buyer_company text,
            title text,
            description text,
            quantity int,
            deadline timestamp,
            created_at timestamp,
            PRIMARY KEY ((status), rfq_id)
        )
        """
    )

    session.execute(
        """
        CREATE TABLE IF NOT EXISTS quotes_by_rfq (
            rfq_id uuid,
            quote_id uuid,
            supplier_id uuid,
            supplier_name text,
            supplier_company text,
            amount double,
            currency text,
            message text,
            status text,
            created_at timestamp,
            PRIMARY KEY ((rfq_id), quote_id)
        )
        """
    )

    session.execute(
        """
        CREATE TABLE IF NOT EXISTS quotes_by_supplier (
            supplier_id uuid,
            quote_id uuid,
            rfq_id uuid,
            rfq_title text,
            amount double,
            currency text,
            message text,
            status text,
            created_at timestamp,
            PRIMARY KEY ((supplier_id), quote_id)
        )
        """
    )


def _ensure_ready() -> None:
    if _keyspace is None:
        init_db()


def shutdown() -> None:
    global _cluster, _session
    if _session is not None:
        _session.shutdown()
        _session = None
    if _cluster is not None:
        _cluster.shutdown()
        _cluster = None


def create_user(
    email: str,
    full_name: str,
    company_name: str,
    role: str,
    password_hash: str,
) -> Optional[Dict[str, Any]]:
    _ensure_ready()
    session = get_cassandra_session()
    email = email.strip().lower()

    existing = session.execute(
        "SELECT email FROM users_by_email WHERE email = %s",
        (email,),
    ).one()
    if existing:
        return None

    user_id = uuid.uuid4()
    created_at = _now()

    session.execute(
        """
        INSERT INTO users_by_email (
            email, user_id, full_name, company_name,
            role, password_hash, created_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (
            email,
            user_id,
            full_name,
            company_name,
            role,
            password_hash,
            created_at,
        ),
    )

    return {
        "email": email,
        "user_id": user_id,
        "full_name": full_name,
        "company_name": company_name,
        "role": role,
        "password_hash": password_hash,
    }


def get_user_by_email(email: str) -> Optional[Dict[str, Any]]:
    _ensure_ready()
    session = get_cassandra_session()
    row = session.execute(
        "SELECT * FROM users_by_email WHERE email = %s",
        (email.strip().lower(),),
    ).one()
    return dict(row) if row else None


def create_rfq(
    buyer_id: uuid.UUID,
    buyer_company: str,
    title: str,
    description: str,
    quantity: int,
    deadline: datetime,
) -> uuid.UUID:
    _ensure_ready()
    session = get_cassandra_session()

    rfq_id = uuid.uuid4()
    created_at = _now()
    status = "open"

    session.execute(
        """
        INSERT INTO rfq_by_id (
            rfq_id, buyer_id, buyer_company, title, description,
            quantity, deadline, status, created_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            rfq_id,
            buyer_id,
            buyer_company,
            title,
            description,
            quantity,
            deadline,
            status,
            created_at,
        ),
    )

    session.execute(
        """
        INSERT INTO rfqs_by_buyer (
            buyer_id, rfq_id, title, description, quantity,
            deadline, status, created_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            buyer_id,
            rfq_id,
            title,
            description,
            quantity,
            deadline,
            status,
            created_at,
        ),
    )

    session.execute(
        """
        INSERT INTO open_rfqs (
            status, rfq_id, buyer_id, buyer_company, title,
            description, quantity, deadline, created_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            status,
            rfq_id,
            buyer_id,
            buyer_company,
            title,
            description,
            quantity,
            deadline,
            created_at,
        ),
    )

    return rfq_id


def get_rfq_by_id(rfq_id: uuid.UUID) -> Optional[Dict[str, Any]]:
    _ensure_ready()
    session = get_cassandra_session()
    row = session.execute(
        "SELECT * FROM rfq_by_id WHERE rfq_id = %s",
        (rfq_id,),
    ).one()
    return dict(row) if row else None


def get_rfqs_for_buyer(buyer_id: uuid.UUID) -> List[Dict[str, Any]]:
    _ensure_ready()
    session = get_cassandra_session()
    rows = session.execute(
        "SELECT * FROM rfqs_by_buyer WHERE buyer_id = %s",
        (buyer_id,),
    )
    return sorted(
        [dict(r) for r in rows],
        key=lambda x: x["created_at"],
        reverse=True,
    )


def get_open_rfqs(limit: int = 100) -> List[Dict[str, Any]]:
    _ensure_ready()
    session = get_cassandra_session()
    rows = session.execute(
        "SELECT * FROM open_rfqs WHERE status = %s LIMIT %s",
        ("open", limit),
    )
    return sorted(
        [dict(r) for r in rows],
        key=lambda x: x["created_at"],
        reverse=True,
    )


def create_quote(
    rfq_id: uuid.UUID,
    supplier_id: uuid.UUID,
    supplier_name: str,
    supplier_company: str,
    amount: float,
    currency: str,
    message: str,
) -> Optional[uuid.UUID]:
    _ensure_ready()
    session = get_cassandra_session()

    rfq = get_rfq_by_id(rfq_id)
    if not rfq or rfq.get("status") != "open":
        return None

    existing_quotes = get_quotes_for_rfq(rfq_id)
    for quote in existing_quotes:
        if quote.get("supplier_id") == supplier_id:
            return None

    quote_id = uuid.uuid4()
    created_at = _now()
    status = "submitted"

    session.execute(
        """
        INSERT INTO quotes_by_rfq (
            rfq_id, quote_id, supplier_id, supplier_name, supplier_company,
            amount, currency, message, status, created_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            rfq_id,
            quote_id,
            supplier_id,
            supplier_name,
            supplier_company,
            amount,
            currency,
            message,
            status,
            created_at,
        ),
    )

    session.execute(
        """
        INSERT INTO quotes_by_supplier (
            supplier_id, quote_id, rfq_id, rfq_title, amount,
            currency, message, status, created_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            supplier_id,
            quote_id,
            rfq_id,
            rfq.get("title", "RFQ"),
            amount,
            currency,
            message,
            status,
            created_at,
        ),
    )

    return quote_id


def get_quotes_for_rfq(rfq_id: uuid.UUID) -> List[Dict[str, Any]]:
    _ensure_ready()
    session = get_cassandra_session()
    rows = session.execute(
        "SELECT * FROM quotes_by_rfq WHERE rfq_id = %s",
        (rfq_id,),
    )
    return sorted([dict(r) for r in rows], key=lambda x: x["created_at"])


def get_quotes_for_supplier(supplier_id: uuid.UUID) -> List[Dict[str, Any]]:
    _ensure_ready()
    session = get_cassandra_session()
    rows = session.execute(
        "SELECT * FROM quotes_by_supplier WHERE supplier_id = %s",
        (supplier_id,),
    )
    return sorted(
        [dict(r) for r in rows],
        key=lambda x: x["created_at"],
        reverse=True,
    )


def _upsert_quote_status(
    quote_row: Dict[str, Any],
    new_status: str,
    rfq_title: str,
) -> None:
    session = get_cassandra_session()
    session.execute(
        """
        INSERT INTO quotes_by_rfq (
            rfq_id, quote_id, supplier_id, supplier_name, supplier_company,
            amount, currency, message, status, created_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            quote_row["rfq_id"],
            quote_row["quote_id"],
            quote_row["supplier_id"],
            quote_row.get("supplier_name", ""),
            quote_row.get("supplier_company", ""),
            float(quote_row.get("amount", 0.0)),
            quote_row.get("currency", "USD"),
            quote_row.get("message", ""),
            new_status,
            quote_row.get("created_at") or _now(),
        ),
    )

    session.execute(
        """
        INSERT INTO quotes_by_supplier (
            supplier_id, quote_id, rfq_id, rfq_title, amount,
            currency, message, status, created_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            quote_row["supplier_id"],
            quote_row["quote_id"],
            quote_row["rfq_id"],
            rfq_title,
            float(quote_row.get("amount", 0.0)),
            quote_row.get("currency", "USD"),
            quote_row.get("message", ""),
            new_status,
            quote_row.get("created_at") or _now(),
        ),
    )


def set_quote_decision(
    rfq_id: uuid.UUID,
    buyer_id: uuid.UUID,
    quote_id: uuid.UUID,
    decision: str,
) -> bool:
    _ensure_ready()
    if decision not in {"accepted", "rejected"}:
        return False

    rfq = get_rfq_by_id(rfq_id)
    if not rfq or rfq.get("buyer_id") != buyer_id:
        return False

    quotes = get_quotes_for_rfq(rfq_id)
    if not quotes:
        return False

    target = None
    for quote in quotes:
        if quote.get("quote_id") == quote_id:
            target = quote
            break

    if target is None:
        return False

    rfq_title = rfq.get("title", "RFQ")

    if decision == "accepted":
        for quote in quotes:
            next_status = (
                "accepted"
                if quote.get("quote_id") == quote_id
                else "rejected"
            )
            _upsert_quote_status(quote, next_status, rfq_title)
    else:
        _upsert_quote_status(target, "rejected", rfq_title)

    return True
