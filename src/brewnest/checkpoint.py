from contextlib import contextmanager

from langgraph.checkpoint.mongodb import MongoDBSaver

from brewnest.config import MONGODB_APP_DB_NAME, MONGODB_DB_NAME
from brewnest.mongo_db import get_mongo_client


@contextmanager
def get_mongo_checkpointer(db_name: str | None = None):
    """Yield a persistent MongoDB checkpointer on the shared client.

    Application documents and LangGraph checkpoints stay in separate
    databases. The shared MongoClient remains open for the process
    lifetime so the graph can keep using checkpoints across requests.
    """

    database_name = db_name or MONGODB_DB_NAME

    if not database_name:
        raise ValueError("Checkpoint database name is missing.")

    if database_name == MONGODB_APP_DB_NAME:
        raise ValueError(
            "Checkpoint data must stay in a separate MongoDB database."
        )

    client = get_mongo_client()
    client.admin.command("ping")
    yield MongoDBSaver(
        client,
        db_name=database_name,
    )
