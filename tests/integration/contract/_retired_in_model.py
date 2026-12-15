"""Run-read properties the SDK model dropped while the bundled OpenAPI artifact still lists them.

The artifact is regenerated from the Backend later. Until then these are the only properties allowed to exist in the
artifact alone; `assert_still_in_artifact` fails the moment the regenerated artifact stops listing them, so the
exemption is removed together with the regeneration instead of outliving it.
"""

from __future__ import annotations

from typing import Any

RETIRED_IN_MODEL: dict[str, set[str]] = {"PublicRunResponse": {"criteria", "statements"}}


def assert_still_in_artifact(schemas: dict[str, Any]) -> None:
    for name, retired in RETIRED_IN_MODEL.items():
        listed = set(schemas[name]["properties"])
        assert retired <= listed, (
            f"{name} no longer lists {sorted(retired - listed)} in the OpenAPI artifact: "
            "remove them from RETIRED_IN_MODEL"
        )
