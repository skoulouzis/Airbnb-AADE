from __future__ import annotations

import argparse
import json
from pathlib import Path

from srevices.climate_resilience_tax_declaration import (
    SECTION_ROWS,
    ClimateResilienceResidenceTaxDeclaration,
    build_section_fields,
)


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


VALUE_ARGS = {
    "businesses": "Πλήθος επιχειρήσεων",
    "rooms": "Available rooms/apartments",
    "beds": "Available beds",
    "used_rooms": "Rooms/apartments used",
    "daily_uses": "Total daily uses",
    "free_daily_uses": "Free daily uses",
}


def _non_negative_int(text: str) -> int:
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("must be zero or greater")
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description="Open a climate resilience tax declaration.")
    parser.add_argument("--credentials-file", default="aade_credentials_secret.json")
    parser.add_argument("--username", help="TAXISnet username (overrides credentials file)")
    parser.add_argument("--password", help="TAXISnet password (overrides credentials file)")
    parser.add_argument("--headless", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--screenshots", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--screenshots-dir", help="Directory for debug screenshots")
    parser.add_argument(
        "--month", type=int, choices=range(1, 13), metavar="1-12", help="Month of the declaration"
    )
    parser.add_argument(
        "--action",
        choices=("submit", "temporary_save"),
        default="submit",
        help="Open the declaration (submit), or temporarily save it after filling",
    )
    parser.add_argument(
        "--section", choices=tuple(SECTION_ROWS),
        help="What to fill: A hotels, B furnished rooms, G1 short-term apartments, "
             "G2 short-term houses, D villas, E furnished residences",
    )
    parser.add_argument("--stars", choices=tuple(SECTION_ROWS["A"]), help="Hotel stars (section A)")
    parser.add_argument(
        "--size", type=_non_negative_int, help="House size in m² (sections G2, E)"
    )
    for name, help_text in VALUE_ARGS.items():
        parser.add_argument(f"--{name.replace('_', '-')}", type=_non_negative_int, help=help_text)
    args = parser.parse_args()

    values = {name: getattr(args, name) for name in VALUE_ARGS if getattr(args, name) is not None}
    form_values = {}
    if values or args.section or args.stars or args.size is not None:
        if not values or not args.section:
            parser.error("filling needs --section and at least one value")
        if args.month is None:
            parser.error("declaration values require --month")
        try:
            form_values = build_section_fields(
                args.section, stars=args.stars, size=args.size, **values
            )
        except ValueError as exc:
            parser.error(str(exc))

    if args.action == "temporary_save" and args.month is None:
        parser.error("--action temporary_save requires --month")

    cfg = _load_credentials_config(args.credentials_file)
    username = args.username if args.username is not None else str(cfg.get("username", ""))
    password = args.password if args.password is not None else str(cfg.get("password", ""))
    headless = args.headless if args.headless is not None else bool(cfg.get("headless", False))
    screenshots = (
        args.screenshots if args.screenshots is not None else bool(cfg.get("screenshots", False))
    )
    screenshots_dir = args.screenshots_dir or str(cfg.get("screenshots_dir", "aade_screenshots"))
    month = args.month
    if not month:
        print(
            "[run] No --month set. Specify --month (1-12) to open a declaration."
        )
        return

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
        svc.submit_declaration_for_period(month)
        if form_values:
            svc.fill_declaration(form_values)

        if args.action == "temporary_save":
            svc.temporary_save_declaration()

        input("[run] Declaration opened. Press Enter to close the browser. ")


if __name__ == "__main__":
    main()

