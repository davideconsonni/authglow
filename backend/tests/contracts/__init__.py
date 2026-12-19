"""Backend-neutral repository contract suite (PG-07).

Tests in this package exercise ONLY the public repository Protocols.
They are parametrized over ``contract_backend`` so adding a backend
means registering a builder in ``conftest.py`` — no duplicated
behaviour tests.
"""
