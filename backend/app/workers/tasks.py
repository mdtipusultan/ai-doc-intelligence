from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor

from app.config import get_settings
from app.db.session import SessionLocal
from app.services.pipeline import process_document_pipeline
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

_inprocess_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="docintel-worker")


@celery_app.task(
    name="app.workers.tasks.process_document_task",
    bind=True,
    max_retries=2,
    default_retry_delay=5,
)
def process_document_task(self, document_id: str) -> dict:
    db = SessionLocal()
    try:
        doc = process_document_pipeline(db, document_id)
        return {"document_id": doc.id, "status": doc.status}
    except Exception as exc:
        logger.exception("Celery task failed for document %s", document_id)
        raise self.retry(exc=exc)
    finally:
        db.close()


def _run_inprocess(document_id: str) -> None:
    db = SessionLocal()
    try:
        process_document_pipeline(db, document_id)
    except Exception:
        logger.exception("In-process background worker failed for document %s", document_id)
    finally:
        db.close()


def enqueue_document_processing(document_id: str, sync: bool = False) -> str:
    """
    Dispatch document processing asynchronously to Celery/Redis when enabled,
    or to the bounded in-process thread pool when running locally without Redis.
    """
    settings = get_settings()
    if sync:
        _run_inprocess(document_id)
        return "sync"

    if not settings.use_inprocess_worker:
        try:
            task = process_document_task.delay(document_id)
            return f"celery:{task.id}"
        except Exception as exc:
            logger.warning(
                "Redis/Celery broker unreachable (%s); falling back to in-process worker.", exc
            )

    _inprocess_pool.submit(_run_inprocess, document_id)
    return "inprocess"
