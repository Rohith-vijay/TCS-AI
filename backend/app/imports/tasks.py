import uuid

from celery import shared_task

from app.imports import processing


@shared_task(name="imports.run", ignore_result=True)
def run_import(job_id: str) -> None:
    processing.run(uuid.UUID(job_id))
