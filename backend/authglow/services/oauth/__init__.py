"""OAuth-domain services.

The ``oauth`` subpackage groups the reusable mechanics behind the
OAuth2/OIDC endpoints: client authentication at the token endpoint
and, from CLEAN-08 onwards, one module per grant handler. Routers
keep parsing, dispatch and response shaping.
"""
