"""Manual corrections from the YAML file in the repo (data/overrides.yaml). They are applied after
every sync, so manual fixes always win."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass

import yaml

log = logging.getLogger(__name__)

ACTIONS = {"exclude", "force_match", "set_field", "add"}
SETTABLE_FIELDS = {
    "title": str,
    "imdb_id": str,
    "year": int,
    "original_language": str,
    "tmdb_rating": float,
    "tmdb_votes": int,
    "is_foreign": bool,
    "is_independent": bool,
    "engagement_date": str,  # applied to the Angelika engagement, ISO date
}


@dataclass
class OverrideSpec:
    action: str
    tmdb_id: int | None = None
    external_id: str | None = None
    field: str | None = None
    value: str | None = None
    note: str | None = None

    def validate(self) -> None:
        if self.action not in ACTIONS:
            raise ValueError(f"unknown override action {self.action!r}; expected one of {sorted(ACTIONS)}")
        if self.action == "force_match" and not (self.external_id and self.tmdb_id):
            raise ValueError("force_match needs external_id and tmdb_id")
        if self.action == "add" and not self.tmdb_id:
            raise ValueError("add needs tmdb_id")
        if self.action == "exclude" and not (self.tmdb_id or self.external_id):
            raise ValueError("exclude needs tmdb_id or external_id")
        if self.action == "set_field":
            if not self.tmdb_id:
                raise ValueError("set_field needs tmdb_id")
            if self.field not in SETTABLE_FIELDS:
                raise ValueError(f"set_field: field must be one of {sorted(SETTABLE_FIELDS)}")


def load_yaml_overrides(path: str) -> list[OverrideSpec]:
    if not path or not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or []
    specs: list[OverrideSpec] = []
    for item in data:
        spec = OverrideSpec(
            action=str(item.get("action", "")),
            tmdb_id=item.get("tmdb_id"),
            external_id=item.get("external_id"),
            field=item.get("field"),
            value=None if item.get("value") is None else str(item.get("value")),
            note=item.get("note"),
        )
        try:
            spec.validate()
        except ValueError as exc:
            log.warning("skipping invalid override in %s: %s", path, exc)
            continue
        specs.append(spec)
    return specs


def coerce(field: str, value: str | None):
    kind = SETTABLE_FIELDS[field]
    if value is None:
        return None
    if kind is bool:
        return value.strip().lower() in {"1", "true", "yes", "y"}
    return kind(value)
