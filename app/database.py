import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.ext.declarative import declarative_base

load_dotenv()

# Read from .env (or the server's environment) so the password isn't in the code.
URL_DATABASE = os.getenv("DATABASE_URL")
if not URL_DATABASE:
    raise RuntimeError(
        "DATABASE_URL is not set. Add it to .env, e.g. "
        "DATABASE_URL=postgresql://user:password@localhost:5432/psy_d"
    )

engine = create_engine(URL_DATABASE)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()
