"""PostgreSQL repository backend (PG-09+).

The package is intentionally import-light: nothing connects to a database at
import time. The application lifespan initializes the engine/session factory
through :func:`authglow.repositories.postgres.db.init_database`; repository
implementations and the Unit of Work obtain the active handles via
``get_engine()`` / ``get_session_factory()``.
"""
