"""Index the shared runbooks (knowledge/runbooks/*.md) into "KnowledgeDocument" (D37).

Runbooks are shared by every organization (no organizationId), so only the owner connection can
write them: the restricted role is refused by row-level security. Unchanged sections are not
re-embedded, and sections or runbooks that were removed are deleted.

From apps/ai-service, with the venv active:
    python index_runbooks.py --dry-run
    python index_runbooks.py --env-file <file with DATABASE_URL> --confirm-host <that URL's host>

The connection string is read from the named file only (never from .env or the environment) and is
never printed; --confirm-host must repeat its host, so the database is always chosen on purpose.
"""

import argparse
import os
import sys
from urllib.parse import urlparse

from dotenv import dotenv_values

from assistant import indexer
from assistant.documents import EMBEDDING_MODEL, Document, runbook_documents

RUNBOOK_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "knowledge", "runbooks")
RESTRICTED_ROLE = "infrasentinel_app"


def load_runbooks(directory: str = RUNBOOK_DIR) -> list[Document]:
    docs = []
    for name in sorted(os.listdir(directory)):
        if name.endswith(".md") and name.lower() != "readme.md":
            with open(os.path.join(directory, name), encoding="utf-8") as f:
                docs += runbook_documents(name[:-3], f.read())
    return docs


def database_url(env_file: str, confirm_host: str) -> str:
    """The owner URL from env_file, refused unless its host is confirm_host."""
    if not os.path.exists(env_file):
        raise SystemExit(f"REFUSED: {env_file} not found")
    url = dotenv_values(env_file).get("DATABASE_URL")
    if not url:
        raise SystemExit(f"REFUSED: {env_file} has no DATABASE_URL")
    parsed = urlparse(url)
    if parsed.hostname != confirm_host:
        raise SystemExit(f"REFUSED: DATABASE_URL in {env_file} is on {parsed.hostname}, "
                         f"but --confirm-host says {confirm_host}")
    if parsed.username == RESTRICTED_ROLE:
        raise SystemExit("REFUSED: runbooks are shared rows; use the owner connection, not the restricted role")
    return url


def main(argv=None, embed=None, connect=None) -> dict | None:
    parser = argparse.ArgumentParser(description="Index the shared runbooks into KnowledgeDocument")
    parser.add_argument("--dry-run", action="store_true", help="list the sections, touch no database")
    parser.add_argument("--env-file", help="file whose DATABASE_URL is the owner connection to write to")
    parser.add_argument("--confirm-host", help="the host of that DATABASE_URL, typed again")
    args = parser.parse_args(argv)

    docs = load_runbooks()
    if args.dry_run:
        for doc in docs:
            print(f"{doc.source_id} #{doc.chunk_index}: {doc.title} ({len(doc.content)} chars)")
        print(f"{len(docs)} sections from {len({d.source_id for d in docs})} runbooks")
        return None
    if not args.env_file or not args.confirm_host:
        parser.error("--env-file and --confirm-host are required (or use --dry-run)")
    url = database_url(args.env_file, args.confirm_host)

    if embed is None:
        from sentence_transformers import SentenceTransformer
        model = SentenceTransformer(EMBEDDING_MODEL)
        embed = lambda texts: model.encode(texts).tolist()
    if connect is None:
        import psycopg2
        connect = psycopg2.connect
    conn = connect(url)
    try:
        with conn, conn.cursor() as cur:
            counts = indexer.sync_runbooks(cur, docs, embed)
    finally:
        conn.close()
    print(f"runbooks on {args.confirm_host}: {counts}")
    return counts


if __name__ == "__main__":
    main(sys.argv[1:])
