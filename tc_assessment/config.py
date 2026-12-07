"""Scan configuration.

Credentials are never stored on this object; they are read from the environment by the live
client at login time only (see ``live/client.py``) so they cannot leak into reports or logs.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class LiveConfig:
    enabled: bool = False
    base_url: str = "http://localhost:8080/tc"
    timeout_s: float = 60.0
    max_retries: int = 3
    backoff_base_s: float = 1.0
    max_response_bytes: int = 50 * 1024 * 1024
    verify_tls: bool = True
    ca_bundle: str | None = None
    # getNRPatternsWithCounters returns pattern strings only (no counter values); still opt-in.
    naming_patterns: bool = True
    # Cad StructureManagement.getRevisionRules (revision *selection* rules, DB objects).
    revision_selection_rules: bool = True

    @classmethod
    def from_env(cls, **overrides) -> "LiveConfig":
        cfg = cls()
        env = os.environ
        if env.get("TC_URL"):
            cfg.base_url = env["TC_URL"].rstrip("/")
        if env.get("TC_TIMEOUT_S"):
            cfg.timeout_s = float(env["TC_TIMEOUT_S"])
        if env.get("TC_MAX_RETRIES"):
            cfg.max_retries = int(env["TC_MAX_RETRIES"])
        if env.get("TC_VERIFY_TLS", "").lower() in ("0", "false", "no"):
            cfg.verify_tls = False
        if env.get("TC_CA_BUNDLE"):
            cfg.ca_bundle = env["TC_CA_BUNDLE"]
        for k, v in overrides.items():
            if v is not None:
                setattr(cfg, k, v)
        return cfg


@dataclass
class ScanConfig:
    model_dir: Path | None = None
    bmide_projects: list[Path] = field(default_factory=list)
    output_dir: Path = Path("output")
    locale: str = "en_US"
    environment_name: str | None = None
    # Explicit classification overrides (template names). Evidence is recorded as "configured".
    custom_templates: set[str] = field(default_factory=set)
    standard_templates: set[str] = field(default_factory=set)
    max_file_bytes: int = 512 * 1024 * 1024
    live: LiveConfig = field(default_factory=LiveConfig)
