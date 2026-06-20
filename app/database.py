import socket
import logging
from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from app.config import settings

logger = logging.getLogger(__name__)

db_url = settings.DATABASE_URL
is_sqlite = db_url.startswith("sqlite")

if not is_sqlite:
    from urllib.parse import urlparse
    parsed = urlparse(db_url)
    host = parsed.hostname
    if host:
        try:
            socket.gethostbyname(host)
        except socket.gaierror:
            logger.warning(f"Database host '{host}' is unreachable. Falling back to local SQLite database.")
            db_url = "sqlite:///./transactions_db.sqlite"
            is_sqlite = True

connect_args = {"check_same_thread": False} if is_sqlite else {}

engine = create_engine(db_url, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
