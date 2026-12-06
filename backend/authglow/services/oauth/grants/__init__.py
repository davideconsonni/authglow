"""Grant handlers for the OAuth2 token endpoint.

One module per ``grant_type``. Each handler receives the parsed
``TokenRequest`` and the ``TokenContext`` and either returns a
``TokenResult`` or raises ``OAuth2Error``; parsing, dispatch and
response shaping stay in ``api/auth.py``.
"""
