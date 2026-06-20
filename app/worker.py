# pyrefly: ignore [missing-import]
from celery import Celery
from app.config import settings
from app.database import engine, Base
import app.models  # Register models

# Ensure tables are created when worker loads
Base.metadata.create_all(bind=engine)

celery_app = Celery(
    "tasks",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=["app.tasks"]
)

celery_app.conf.update(
    task_track_started=True,
    result_extended=True,
    timezone="UTC"
)
