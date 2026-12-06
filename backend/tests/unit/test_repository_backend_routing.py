"""Every service default repository must resolve through the backend registry.

Nine services used to build their ``File*Repository`` directly, which meant
``REPOSITORY_BACKEND`` was silently ignored for them: selecting another backend
changed nothing, because only the injected path honoured it.

These tests pin the contract. With an unregistered backend the service
constructor must fail fast with ``ValueError`` coming from
``repositories.dependencies``; a service that constructs a file repository on
its own would keep working and make this test fail.
"""

from typing import Any, Type

import pytest

from authglow.services.csrf import CSRFTokenService
from authglow.services.device_auth import DeviceAuthorizationService
from authglow.services.email_verification import EmailVerificationService
from authglow.services.oauth2 import OAuth2Service
from authglow.services.oauth_client import OAuth2ClientStorage
from authglow.services.oauth_consent import OAuth2ConsentService
from authglow.services.password_reset import PasswordResetService
from authglow.services.phone_verification import PhoneVerificationService
from authglow.services.session import SessionService


@pytest.mark.parametrize(
    "service_class",
    [
        CSRFTokenService,
        DeviceAuthorizationService,
        EmailVerificationService,
        OAuth2Service,
        OAuth2ClientStorage,
        OAuth2ConsentService,
        PasswordResetService,
        PhoneVerificationService,
        SessionService,
    ],
)
def test_default_repository_resolves_through_registry(
    service_class: Type[Any], test_settings
) -> None:
    settings = test_settings.model_copy(update={"repository_backend": "no-such-backend"})

    with pytest.raises(ValueError, match="Unknown repository_backend"):
        service_class(settings=settings)


def test_error_names_the_missing_backend(test_settings) -> None:
    settings = test_settings.model_copy(update={"repository_backend": "no-such-backend"})

    with pytest.raises(ValueError) as excinfo:
        SessionService(settings=settings)

    assert "no-such-backend" in str(excinfo.value)
