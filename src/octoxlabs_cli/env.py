"""The environment variables the CLI reads."""

from typing import Final

ENV_URL: Final = "OCTOXLABS_URL"
ENV_TOKEN: Final = "OCTOXLABS_TOKEN"  # noqa: S105 - a variable name, not a secret
ENV_VERIFY_SSL: Final = "OCTOXLABS_VERIFY_SSL"
ENV_NO_TOKEN_CACHE: Final = "OCTOXLABS_NO_TOKEN_CACHE"  # noqa: S105 - a variable name, not a secret
ENV_OUTPUT: Final = "OCTOXLABS_OUTPUT"
ENV_TIMEOUT: Final = "OCTOXLABS_TIMEOUT"
ENV_DEBUG: Final = "OCTOXLABS_DEBUG"
ENV_NO_UPDATE_CHECK: Final = "OCTOXLABS_NO_UPDATE_CHECK"
