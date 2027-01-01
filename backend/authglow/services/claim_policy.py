"""Service layer for the per-OAuth2-client and per-API-key claim
policy system.

The claim policy is a list of declarative rules (see
:class:`authglow.models.claim_policy.ClientClaimPolicy` and
:class:`authglow.models.api_key_claim_policy.APIKeyClaimPolicy`)
that decide which custom claims are embedded in access
tokens, ID tokens, and UserInfo responses. The service
interprets the rules at token-issuance time and produces a
flat ``dict`` of ``claim_name -> value`` that the JWT service
then merges into the token payload via the ``extra_claims``
parameter.

Design notes
------------

* **No back-compat with the pre-policy plain ``permissions`` /
  ``roles`` claims** (build-phase decision). The default
  emitted claims for any client without an explicit policy
  are the *namespaced* RBAC claims, never the plain ones.
* **Reserved claim protection.** The JWT service refuses to
  let ``extra_claims`` override the cryptographic anchors
  (``iss``, ``sub``, ``aud``, ``exp``, ``iat``, ``jti``,
  ``azp``, ``cnf``) — they are baked in by the JWT service
  and stay there.
* **Scope gating.** A rule with ``required_scope`` is skipped
  if the requested scope is not in the scope set the user /
  client has approved. The filter happens in this service
  before the dict is returned, so the JWT service does not
  need to know about scopes-vs-claim-policies.
* **Merge semantics — DIFFERENT per issuer:**
  - OAuth client policy REPLACES the default first-party
    rules (the saved rules are the entire emission set).
  - API key policy MERGES with the default first-party
    rules (the standard RBAC roles + permissions claims
    are always emitted in addition to the key-specific
    ones). The operational reason: an admin who configures
    an API key typically wants RBAC claims PLUS a couple of
    key-specific ones, not the loss of the standard
    claims.
* **Lazy imports.** The RBAC service is imported lazily inside
  :meth:`build_claims` to avoid the historical circular
  dependency between ``services.user`` and ``services.rbac``.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

import structlog

from authglow.core.config import Settings, get_settings
from authglow.core.datetime import utcnow
from authglow.core.json_types import JsonDict
from authglow.models.api_key import APIKey
from authglow.models.api_key_claim_policy import APIKeyClaimPolicy
from authglow.models.claim_policy import (
    BUILTIN_TEMPLATES,
    ClaimRule,
    ClaimSource,
    ClaimSourceConfig,
    ClaimTarget,
    ClaimTemplate,
    ClientClaimPolicy,
    render_template_claim_name,
)
from authglow.models.user import User
from authglow.repositories.protocols import (
    APIKeyClaimPolicyRepository,
    ClientClaimPolicyRepository,
)

# Claims the JWT service bakes in itself. The claim policy
# MUST NOT be able to override them — the policy can only add
# new claims. The set is the same across access token, ID
# token, and refresh token.
RESERVED_CLAIMS: frozenset[str] = frozenset(
    {
        "iss",
        "sub",
        "aud",
        "exp",
        "iat",
        "nbf",
        "jti",
        "azp",
        "cnf",
        "token_type",
        "client_id",
        "scope",
    }
)

logger = structlog.get_logger("authglow.audit")

# Elapsed time above which a CUSTOM resolver emission is logged
# as ``claim_resolver_slow`` (structured, dashboard-friendly).
# Per-rule override via ``source_config.custom_config["warn_after_s"]``.
SLOW_RESOLVER_WARN_SECONDS: float = 1.0


@dataclass(frozen=True)
class ClaimResolveContext:
    """Everything a custom claim resolver may need, in one object.

    Frozen so resolvers cannot mutate shared per-request state.
    New fields can be added without breaking existing resolvers.
    """

    user: Optional[User] = None
    api_key: Optional[APIKey] = None
    rbac_roles: List[str] = field(default_factory=list)
    rbac_permissions: List[str] = field(default_factory=list)
    client_id: Optional[str] = None
    api_key_id: Optional[str] = None
    scopes: List[str] = field(default_factory=list)
    target: ClaimTarget = ClaimTarget.ACCESS_TOKEN


# A claim resolver takes the rule plus the frozen per-request
# context and returns the claim value (or ``None`` to skip).
# Must be async — resolvers typically call out to external
# systems (CRM, feature flags). Keep them fast: slow resolvers
# are logged as ``claim_resolver_slow`` and failures never
# break token issuance (the claim is skipped).
ClaimResolver = Callable[[ClaimRule, ClaimResolveContext], Awaitable[Any]]

_RESOLVERS: Dict[str, ClaimResolver] = {}


def register_claim_resolver(name: str, resolver: ClaimResolver) -> None:
    """Register (or replace) a named custom claim resolver.

    A resolver backs rules with ``source=CUSTOM`` and
    ``source_config.custom_resolver == name``::

        async def crm_tier(rule, ctx):
            field = (rule.source_config.custom_config or {}).get("crm_field")
            ...

        register_claim_resolver("crm_tier", crm_tier)

    Registration must run before the rules are saved (unknown
    names are rejected with 422) and before tokens are issued
    (import the plugin module at app startup).
    """
    _RESOLVERS[name] = resolver


def _check_custom_resolvers_registered(rules: List[ClaimRule]) -> None:
    """Fail fast on CUSTOM rules pointing at unknown resolvers.

    Called by the save paths so the admin API surfaces a 422
    instead of persisting an unresolvable policy.
    """
    unknown = sorted(
        {
            str(rule.source_config.custom_resolver)
            for rule in rules
            if rule.source == ClaimSource.CUSTOM
            and (rule.source_config.custom_resolver or "") not in _RESOLVERS
        }
    )
    if unknown:
        registered = ", ".join(sorted(_RESOLVERS)) or "none"
        raise ValueError(
            f"Unknown custom claim resolver(s): {', '.join(unknown)}. Registered: {registered}."
        )


class ClaimPolicyService:
    """Build the claim dict the JWT service merges into a token.

    The service is stateless — it loads the policy from the
    repositories on each :meth:`build_claims` call. Admin writes
    go through :meth:`save_policy` / :meth:`save_api_key_policy`
    and :meth:`delete_policy` / :meth:`delete_api_key_policy`,
    which refresh ``updated_at`` before persisting.
    """

    def __init__(
        self,
        repository: Optional[ClientClaimPolicyRepository] = None,
        api_key_repository: Optional[APIKeyClaimPolicyRepository] = None,
        *,
        settings: Optional[Settings] = None,
    ) -> None:
        self.settings: Settings = settings or get_settings()
        if repository is not None:
            self._repository: ClientClaimPolicyRepository = repository
        else:
            from authglow.repositories.dependencies import (
                get_claim_policy_repository,
            )

            self._repository = get_claim_policy_repository(settings=self.settings)
        if api_key_repository is not None:
            self._api_key_repository: APIKeyClaimPolicyRepository = api_key_repository
        else:
            from authglow.repositories.dependencies import (
                get_api_key_claim_policy_repository,
            )

            self._api_key_repository = get_api_key_claim_policy_repository(
                settings=self.settings,
            )

    # ------------------------------------------------------------------
    # Read path — used at every token-issuance call site
    # ------------------------------------------------------------------

    async def get_policy(self, client_id: str) -> Optional[ClientClaimPolicy]:
        """Return the saved policy for *client_id*, or ``None``."""
        return await self._repository.get_by_client(client_id)

    async def get_api_key_policy(self, api_key_id: str) -> Optional[APIKeyClaimPolicy]:
        """Return the saved policy for *api_key_id*, or ``None``."""
        return await self._api_key_repository.get_by_api_key(api_key_id)

    async def build_claims(
        self,
        user: Optional[User] = None,
        *,
        client_id: Optional[str] = None,
        api_key_id: Optional[str] = None,
        api_key: Optional[APIKey] = None,
        scopes: Optional[List[str]] = None,
        target: ClaimTarget = ClaimTarget.ACCESS_TOKEN,
    ) -> JsonDict:
        """Return the ``extra_claims`` dict for the given target.

        Two issuer flows are supported, mutually exclusive at
        call time:

        * **OAuth client** (``client_id`` set): the saved
          ``ClientClaimPolicy`` REPLACES the default rule
          set (the admin's saved rules are the entire
          emission).
        * **API key** (``api_key_id`` set): the saved
          ``APIKeyClaimPolicy`` REPLACES the default rule
          set. A brand-new key with no saved policy emits
          no extra claims — the admin opts in via the Claims
          tab. This matches the admin UI's promise ("0 custom
          rules" → no namespaced RBAC claims in the token) and
          aligns API key semantics with OAuth client semantics.
          To emit the namespaced RBAC roles / permissions
          defaults on an API key, add explicit rules with
          source ``RBAC_ROLES`` / ``RBAC_PERMISSIONS``.

        For first-party flows with neither parameter set the
        default first-party rules are used as-is.

        Args:
            user: The authenticated user the token is issued
                for. May be ``None`` for the
                ``client_credentials`` grant where the
                subject is the client itself, not a user —
                in that case ``RBAC_ROLES``,
                ``RBAC_PERMISSIONS`` and ``USER_FIELD``
                rules produce no value.
            client_id: The OAuth2 client (None for first-party
                flows and for API key flows).
            api_key_id: The API key id (None unless the token
                is issued via ``/api/token/api-key``).
            api_key: The ``APIKey`` instance — must be passed
                alongside ``api_key_id`` so the
                ``API_KEY_FIELD`` source can read attributes
                from it. The service does not re-fetch the
                key (the route handler already has it from
                ``validate_and_track``).
            scopes: The scopes the user / client / key has
                approved for this token (used for
                ``required_scope`` filtering).
            target: Which token the dict will be merged into.

        Returns:
            A ``dict`` of ``claim_name -> value`` to be merged
            into the JWT payload by :class:`JWTService`. Empty
            dict if no rule produces a value. Reserved claims
            (``iss``, ``sub``, ``aud``, ...) are filtered out.
        """
        if client_id is not None and api_key_id is not None:
            # Programming error — the two issuer paths are
            # mutually exclusive. The JWT layer treats this as
            # a bug.
            raise ValueError("build_claims accepts at most one of client_id / api_key_id")

        scope_set = set(scopes or [])

        if client_id is not None:
            # OAuth client flow: saved policy REPLACES default
            saved = await self._repository.get_by_client(client_id)
            active_rules = saved.rules if saved is not None else self._default_rules()
        elif api_key_id is not None:
            # API key flow: saved policy REPLACES the default rule
            # set. With no saved policy, ``active_rules`` is empty
            # and the JWT carries only standard claims — no
            # implicit namespaced RBAC roles / permissions. The
            # admin adds those explicitly via the Claims tab.
            saved_api_key = await self._api_key_repository.get_by_api_key(api_key_id)
            active_rules = saved_api_key.rules if saved_api_key is not None else []
        else:
            # First-party default (cookie auth, password
            # login, MFA completion, etc.).
            active_rules = self._default_rules()

        # Pre-compute RBAC role + permission lists once per
        # call. When there is no user, both lists stay
        # empty — RBAC sources have no subject to look up.
        if user is not None:
            rbac_roles, rbac_permissions = await self._resolve_rbac(user.id)
        else:
            rbac_roles, rbac_permissions = [], []

        claims: JsonDict = {}
        ctx = ClaimResolveContext(
            user=user,
            api_key=api_key,
            rbac_roles=list(rbac_roles),
            rbac_permissions=list(rbac_permissions),
            client_id=client_id,
            api_key_id=api_key_id,
            scopes=sorted(scope_set),
            target=target,
        )
        for rule in active_rules:
            if target not in rule.include_in:
                continue
            if rule.required_scope and rule.required_scope not in scope_set:
                continue
            if rule.claim_name in RESERVED_CLAIMS:
                continue
            value = await self._resolve_source(rule, ctx)
            if value is None:
                continue
            # Last-wins semantics — saved rules (evaluated
            # after the default) override default emissions
            # on conflict. This is the API key merge semantic.
            claims[rule.claim_name] = value

        return claims

    # ------------------------------------------------------------------
    # Write path — used by the admin API
    # ------------------------------------------------------------------

    async def save_policy(
        self,
        client_id: str,
        rules: List[ClaimRule],
    ) -> ClientClaimPolicy:
        """Replace the saved policy for *client_id*.

        If *rules* is empty, the saved policy is deleted
        (reverting to the default). This keeps "no rules" and
        "no policy file" indistinguishable from the consumer's
        point of view.
        """
        if rules:
            _check_custom_resolvers_registered(rules)
            existing = await self._repository.get_by_client(client_id)
            policy = ClientClaimPolicy(
                client_id=client_id,
                rules=rules,
                schema_version=1,
                created_at=existing.created_at if existing else utcnow(),
                updated_at=utcnow(),
            )
            await self._repository.save(policy)
            return policy
        await self._repository.delete(client_id)
        # Caller asked for the "no policy" semantics — return
        # a fresh ClientClaimPolicy with the default rules so
        # the admin UI has something to display / diff against.
        return ClientClaimPolicy(
            client_id=client_id,
            rules=self._default_rules(),
        )

    async def delete_policy(self, client_id: str) -> bool:
        """Remove the saved policy for *client_id*. Returns
        ``True`` on success, ``False`` if no policy was set."""
        return await self._repository.delete(client_id)

    # ------------------------------------------------------------------
    # Write path — API key policy
    # ------------------------------------------------------------------

    async def save_api_key_policy(
        self,
        api_key_id: str,
        rules: List[ClaimRule],
    ) -> APIKeyClaimPolicy:
        """Replace the saved policy for *api_key_id*.

        If *rules* is empty, the saved policy is deleted
        and the synthetic return reflects the "no policy"
        state (empty rules). The API key flow REPLACES the
        default rule set, so deleting the saved policy
        removes all extra claims from the token — the
        admin opts back in by saving explicit rules.
        """
        if rules:
            _check_custom_resolvers_registered(rules)
            existing = await self._api_key_repository.get_by_api_key(api_key_id)
            policy = APIKeyClaimPolicy(
                api_key_id=api_key_id,
                rules=rules,
                schema_version=1,
                created_at=existing.created_at if existing else utcnow(),
                updated_at=utcnow(),
            )
            await self._api_key_repository.save(policy)
            return policy
        await self._api_key_repository.delete(api_key_id)
        return APIKeyClaimPolicy(
            api_key_id=api_key_id,
            rules=[],
        )

    async def delete_api_key_policy(self, api_key_id: str) -> bool:
        """Remove the saved policy for *api_key_id*. Returns
        ``True`` on success, ``False`` if no policy was set."""
        return await self._api_key_repository.delete(api_key_id)

    # ------------------------------------------------------------------
    # Template helpers
    # ------------------------------------------------------------------

    def list_templates(self) -> List[ClaimTemplate]:
        """Return the built-in templates (display order)."""
        return list(BUILTIN_TEMPLATES)

    def apply_template(
        self,
        template_id: str,
        *,
        include_in: Optional[List[ClaimTarget]] = None,
        required_scope: Optional[str] = None,
    ) -> ClaimRule:
        """Materialise a built-in template into a :class:`ClaimRule`.

        The relative ``claim_name`` of the template is expanded
        against :attr:`Settings.claim_namespace`. The caller may
        override ``include_in`` / ``required_scope`` to specialise
        the template (e.g. "only emit RBAC roles into the ID
        token when the ``roles`` scope is approved").
        """
        template = next((t for t in BUILTIN_TEMPLATES if t.id == template_id), None)
        if template is None:
            raise ValueError(f"Unknown claim template: {template_id!r}")
        resolved_name = render_template_claim_name(
            template.claim_name, self.settings.claim_namespace
        )
        return ClaimRule(
            claim_name=resolved_name,
            source=template.source,
            source_config=template.source_config.model_copy(deep=True),
            include_in=include_in if include_in is not None else list(template.include_in),
            required_scope=(
                required_scope if required_scope is not None else template.required_scope
            ),
            description=template.description,
        )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _default_rules(self) -> List[ClaimRule]:
        """The default rule set applied to clients without a
        saved policy and to first-party flows with no
        ``client_id``.

        Note: API key flows (``api_key_id`` set) no longer
        consult this method — they REPLACE the default with
        the saved policy (or empty rules when no policy is
        configured). See :meth:`build_claims` for the
        rationale.

        The default is a single OIDC-compliant rule pair: the
        namespaced RBAC roles + permissions claims, both into
        the access token. ID token + UserInfo are not in the
        default — the admin opts in via the UI for those
        targets, per OIDC §5.5 (the resource server can also
        call the UserInfo endpoint for the same data).
        """
        ns = self.settings.claim_namespace.rstrip("/")
        return [
            ClaimRule(
                claim_name=f"{ns}/roles",
                source=ClaimSource.RBAC_ROLES,
                include_in=[ClaimTarget.ACCESS_TOKEN],
                description=None,
            ),
            ClaimRule(
                claim_name=f"{ns}/permissions",
                source=ClaimSource.RBAC_PERMISSIONS,
                include_in=[ClaimTarget.ACCESS_TOKEN],
                description=None,
            ),
        ]

    @staticmethod
    async def _resolve_rbac(user_id: str) -> tuple[List[str], List[str]]:
        """Resolve RBAC roles and permissions for a user.

        Returns ``(roles, permissions)`` as plain lists. Both may
        be empty. The RBAC service is imported lazily to avoid
        the circular dep with ``services.user``.
        """
        try:
            from authglow.services.rbac import RBACService

            rbac = RBACService()
            permissions: List[str] = sorted(await rbac.get_user_permissions(user_id))
            user_roles = await rbac.get_user_roles(user_id)
            role_names: List[str] = []
            for ur in user_roles or []:
                role = await rbac.get_role(ur.role_id)
                if role:
                    role_names.append(role.name)
            role_names = sorted(set(role_names))
            return role_names, permissions
        except Exception:
            return [], []

    @staticmethod
    async def _resolve_source(rule: ClaimRule, ctx: ClaimResolveContext) -> Any:
        """Read the value for a single rule from its declared
        source. ``None`` means "skip — do not emit this claim"
        (used by :class:`USER_FIELD` when the user / attribute
        is absent, by :class:`API_KEY_FIELD` when the API key
        / attribute is absent, by :class:`STATIC` when
        the literal is ``None``, and by :class:`CUSTOM` when
        the resolver is missing, failing, or returns ``None``
        — a custom resolver never breaks token issuance).
        """
        cfg: ClaimSourceConfig = rule.source_config
        if rule.source == ClaimSource.USER_FIELD:
            if ctx.user is None:
                return None
            assert cfg.user_field is not None  # guaranteed by validator
            return getattr(ctx.user, cfg.user_field, None)
        if rule.source == ClaimSource.RBAC_ROLES:
            return list(ctx.rbac_roles)
        if rule.source == ClaimSource.RBAC_PERMISSIONS:
            return list(ctx.rbac_permissions)
        if rule.source == ClaimSource.STATIC:
            return cfg.value
        if rule.source == ClaimSource.API_KEY_FIELD:
            if ctx.api_key is None:
                return None
            assert cfg.api_key_field is not None  # guaranteed by validator
            return getattr(ctx.api_key, cfg.api_key_field, None)
        if rule.source == ClaimSource.JWT_META:
            # The JWT service handles its own meta — for now we
            # do not duplicate the ``iss`` / ``aud`` / ``azp``
            # writes. If a future rule wants to alias them
            # under a namespaced claim, the JWT service will
            # receive the request as an extra_claim and skip
            # it (reserved). This branch is kept as a hook for
            # the (rare) case of wanting ``sub`` mirrored into
            # a custom claim — that needs a richer value, so
            # the service returns None for now.
            return None
        if rule.source == ClaimSource.CUSTOM:
            resolver = _RESOLVERS.get(cfg.custom_resolver or "")
            if resolver is None:
                logger.warning(
                    "claim_resolver_missing",
                    resolver=cfg.custom_resolver,
                    claim_name=rule.claim_name,
                )
                return None
            warn_after = SLOW_RESOLVER_WARN_SECONDS
            if isinstance(cfg.custom_config, dict):
                try:
                    warn_after = float(cfg.custom_config.get("warn_after_s", warn_after))
                except (TypeError, ValueError):
                    warn_after = SLOW_RESOLVER_WARN_SECONDS
            start = time.perf_counter()
            try:
                value = await resolver(rule, ctx)
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                logger.warning(
                    "claim_resolver_failed",
                    resolver=cfg.custom_resolver,
                    claim_name=rule.claim_name,
                    error_type=type(exc).__name__,
                    elapsed_ms=round(elapsed_ms, 1),
                )
                return None
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            if elapsed_ms > warn_after * 1000.0:
                logger.warning(
                    "claim_resolver_slow",
                    resolver=cfg.custom_resolver,
                    claim_name=rule.claim_name,
                    elapsed_ms=round(elapsed_ms, 1),
                    threshold_ms=round(warn_after * 1000.0, 1),
                )
            return value
        return None
