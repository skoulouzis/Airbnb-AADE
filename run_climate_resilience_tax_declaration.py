from __future__ import annotations

import json
import os
from pathlib import Path

from srevices.climate_resilience_tax_declaration import (
    ClimateResilienceResidenceTaxDeclaration,
)


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _load_credentials_config(path: str) -> dict:
    file_path = Path(path)
    if not file_path.exists():
        return {}

    try:
        payload = json.loads(file_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Credentials file is not valid JSON: {file_path}"
        ) from exc

    if not isinstance(payload, dict):
        raise ValueError(
            f"Credentials file must contain a JSON object: {file_path}"
        )

    return payload


def main() -> None:
    # ── Configuration ──────────────────────────────────────────────────────────
    # All settings can be overridden via environment variables.
    #
    #   AADE_CREDENTIALS_FILE   Path to the JSON credentials file
    #                           (default: aade_credentials_secret.json)
    #   AADE_USERNAME           TAXISnet AFM (overrides credentials file)
    #   AADE_PASSWORD           TAXISnet password (overrides credentials file)
    #   AADE_HEADLESS           Run Chrome headless: 1 / true / yes (default: false)
    #   AADE_SCREENSHOTS        Save debug screenshots: 1 / true / yes (default: false)
    #   AADE_SCREENSHOTS_DIR    Directory for screenshots (default: aade_screenshots)
    #
    #   CLIMATE_PERIOD_HINT     Substring to identify the target period row,
    #                           e.g. "02/2026" or "2ος Μήνας" (default: unset → summary only)
    #   CLIMATE_ACTION          "submit" or "edit"  (default: summary only)
    # ──────────────────────────────────────────────────────────────────────────

    credentials_file = os.getenv("AADE_CREDENTIALS_FILE", "aade_credentials_secret.json")
    cfg = _load_credentials_config(credentials_file)

    username = os.getenv("AADE_USERNAME", str(cfg.get("username", "")))
    password = os.getenv("AADE_PASSWORD", str(cfg.get("password", "")))
    headless = _env_bool("AADE_HEADLESS", default=bool(cfg.get("headless", False)))
    screenshots = _env_bool(
        "AADE_SCREENSHOTS", default=bool(cfg.get("screenshots", False))
    )
    screenshots_dir = os.getenv(
        "AADE_SCREENSHOTS_DIR",
        str(cfg.get("screenshots_dir", "aade_screenshots")),
    )

    # Which period to act on (e.g. "02/2026", "2ος Μήνας", "01/02/2026").
    # Leave empty to only print the obligations summary without taking action.
    period_hint: str = os.getenv("CLIMATE_PERIOD_HINT", "").strip()

    # "submit"  → click Υποβολή  for the period
    # "edit"    → click Επεξεργασία Δηλώσεων for the period
    # anything else (or empty) → print summary only
    action: str = os.getenv("CLIMATE_ACTION", "").strip().lower()

    with ClimateResilienceResidenceTaxDeclaration(
        headless=headless,
        screenshots_enabled=screenshots,
        screenshots_dir=screenshots_dir,
        username=username,
        password=password,
        timeout_seconds=60,
    ) as svc:
        svc.open_declaration_page()
        svc.print_obligations_summary()

        if not period_hint:
            print(
                "[run] No CLIMATE_PERIOD_HINT set — showing summary only.\n"
                "      Set CLIMATE_PERIOD_HINT (e.g. '02/2026') and "
                "CLIMATE_ACTION ('submit' or 'edit') to take action."
            )
            return

        if action == "submit":
            svc.submit_declaration_for_period(period_hint)
        elif action == "edit":
            svc.edit_declarations_for_period(period_hint)
        else:
            print(
                f"[run] Period hint is '{period_hint}' but CLIMATE_ACTION is not set "
                f"or not recognised (got: '{action}').\n"
                f"      Set CLIMATE_ACTION to 'submit' or 'edit'."
            )


if __name__ == "__main__":
    main()

