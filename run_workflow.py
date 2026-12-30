"""Monthly workflow: TinyDB reservations -> AADE stay declarations -> climate resilience tax."""
from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from tinydb import Query, TinyDB

from run_climate_resilience_tax_declaration import _load_credentials_config, _non_negative_int
from srevices.aade_declaration import AADEDeclaration
from srevices.climate_resilience_tax_declaration import (
    SECTION_ROWS,
    ClimateResilienceResidenceTaxDeclaration,
    build_section_fields,
)
from srevices.mx_forwarder import MXForwarder


def _parse_date(value: str) -> date:
    return datetime.strptime(value, "%d/%m/%Y").date()


def stay_dates(reservation: dict) -> tuple[date, date]:
    checkin = _parse_date(reservation["checkin"])
    checkout = _parse_date(reservation["checkout"])
    if checkout <= checkin:
        raise ValueError(
            f"Reservation {reservation.get('reservation_id')} has checkout "
            f"{reservation['checkout']} not after checkin {reservation['checkin']}."
        )
    return checkin, checkout


def nights_in_month(reservation: dict, year: int, month: int) -> int:
    """Nights of the stay that fall in the month; the checkout day is not a night."""
    checkin, checkout = stay_dates(reservation)
    first = date(year, month, 1)
    next_first = date(year + month // 12, month % 12 + 1, 1)
    return max(0, (min(checkout, next_first) - max(checkin, first)).days)


def format_amount(value: str) -> str:
    """Convert an email amount such as ``1,245.67`` to the form's ``1245,67``."""
    return f"{float(value.strip('.,').replace(',', '')):.2f}".replace(".", ",")


def declaration_data(reservation: dict, payment_method: str) -> dict:
    reservation_id = reservation.get("reservation_id")
    if not reservation.get("host_payout"):
        raise ValueError(f"Reservation {reservation_id} has no amount (host_payout).")
    return {
        "arrival_date": reservation["checkin"],
        "departure_date": reservation["checkout"],
        "total_rent": format_amount(reservation["host_payout"]),
        "payment_method": payment_method,
        "platform": "Airbnb",
        # Emails carry no nationality or passport; the form falls back to the reservation id.
        "is_foreigner": True,
        "reservation_id": reservation_id,
        "tenant_full_name": reservation.get("guest"),
        "notes": f"κωδικός_κράτησης:{reservation_id}",
    }


def load_reservations(db_path: Path) -> list[dict]:
    if not db_path.exists():
        raise FileNotFoundError(f"{db_path} not found. Import reservations with main.py first.")
    with TinyDB(db_path) as db:
        rows = db.table("reservations").all()
    return [row for row in rows if row.get("status") != "canceled"]


def mark_declared(db_path: Path, reservation: dict) -> None:
    with TinyDB(db_path) as db:
        db.table("reservations").update(
            {"aade_declared_at": datetime.now(timezone.utc).isoformat()},
            Query().reservation_key == reservation["reservation_key"],
        )


class Report:
    """Outcome of each step of a run, for the notification."""

    def __init__(self) -> None:
        self.stays: dict[str, tuple[str, str]] = {}
        self.climate_status = ""
        self.climate_nights: list[str] = []

    def stay(self, reservation: dict, status: str, reason: str = "") -> None:
        name = (
            f"{reservation.get('reservation_id')} "
            f"({reservation['checkin']} - {reservation['checkout']})"
        )
        self.stays[name] = (status, " ".join(reason.split())[:500])

    @property
    def failed(self) -> bool:
        return any(status == "FAILED" for status, _ in self.stays.values())

    def lines(self) -> list[str]:
        lines = []
        for group in ("SUCCEEDED", "FAILED", "UNKNOWN", "NOT ATTEMPTED", "ALREADY DECLARED"):
            matches = [(name, why) for name, (status, why) in self.stays.items() if status == group]
            if matches:
                lines.append(f"AADE stay declarations {group}:")
                lines += [f"  {name}: {why}" if why else f"  {name}" for name, why in matches]
        if self.climate_status:
            lines.append(f"Climate resilience tax {self.climate_status}:")
            lines += [f"  {entry}" for entry in self.climate_nights]
        return lines


def declare_stays(
    pending: list[tuple[dict, dict]], cfg: dict, args: argparse.Namespace, report: Report
) -> None:
    with AADEDeclaration(
        headless=bool(cfg.get("headless", False)),
        property_id=str(cfg.get("property_id", "0000")),
        screenshots_enabled=bool(cfg.get("screenshots", False)),
        screenshots_dir=str(cfg.get("screenshots_dir", "aade_screenshots")),
        timeout_seconds=60,
    ) as aade:
        aade.open_property_page()
        aade.login(str(cfg.get("username", "")), str(cfg.get("password", "")))
        for reservation, data in pending:
            # Stays this way only if the run is interrupted during the steps below.
            report.stay(reservation, "UNKNOWN", "interrupted, check AADE")
            try:
                aade.open_property_page()
                aade.click_new_declaration()
                aade.fill_declaration_fields(data)
                aade.save_draft()
                mark_declared(args.db_path, reservation)
            except Exception as exc:
                report.stay(reservation, "FAILED", f"{type(exc).__name__}: {exc}")
                print(f"AADE draft failed for {data['reservation_id']}: {exc}", file=sys.stderr)
            else:
                report.stay(reservation, "SUCCEEDED")
                print(f"Saved AADE draft for {data['reservation_id']}.")
        input("Review the AADE drafts, then press Enter to continue. ")


def declare_climate_tax(form_values: dict, cfg: dict, args: argparse.Namespace) -> None:
    with ClimateResilienceResidenceTaxDeclaration(
        headless=bool(cfg.get("headless", False)),
        screenshots_enabled=bool(cfg.get("screenshots", False)),
        screenshots_dir=str(cfg.get("screenshots_dir", "aade_screenshots")),
        username=str(cfg.get("username", "")),
        password=str(cfg.get("password", "")),
        timeout_seconds=60,
    ) as svc:
        svc.open_declaration_page()
        period = f"{args.month:02d}/{args.year}"
        if not any(o.date_start.endswith(period) for o in svc.get_obligations()):
            raise ValueError(f"The obligations page has no row for {period}.")
        svc.submit_declaration_for_period(args.month)
        svc.fill_declaration(form_values)
        svc.temporary_save_declaration()
        input("Review the climate tax draft, then press Enter to close the browser. ")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, required=True)
    parser.add_argument("--month", type=int, required=True, choices=range(1, 13), metavar="1-12")
    parser.add_argument("--db-path", type=Path, default=Path("reservations_db.json"))
    parser.add_argument("--credentials-file", default="aade_credentials_secret.json")
    parser.add_argument("--dry-run", action="store_true", help="Print the plan; open no browser")
    parser.add_argument("--skip-aade", action="store_true", help="Skip the stay declarations")
    parser.add_argument("--skip-climate", action="store_true", help="Skip the climate resilience tax")
    parser.add_argument("--redeclare", action="store_true", help="Include already declared stays")
    parser.add_argument("--payment-method", default="Μετρητά", help="AADE value or label")
    parser.add_argument("--section", choices=tuple(SECTION_ROWS), help="Climate tax form section")
    parser.add_argument("--stars", choices=tuple(SECTION_ROWS["A"]), help="Section A only")
    parser.add_argument("--size", type=_non_negative_int, help="m² (sections G2, E)")
    for name in ("businesses", "rooms", "beds", "used-rooms", "free-daily-uses"):
        parser.add_argument(f"--{name}", type=_non_negative_int)
    parser.add_argument("--notify-inbox", default="hub-pzq68", help="MX Forwarder test inbox")
    parser.add_argument(
        "--mx-token", default="mx-forwarder_credentials_secret.json", help="MX Forwarder API key file"
    )
    return parser


def notify(args: argparse.Namespace, succeeded: bool, details: list[str]) -> None:
    status = "SUCCESS" if succeeded else "FAILURE"
    try:
        MXForwarder(token_path=args.mx_token).send_notification(
            f"AADE workflow {args.month:02d}/{args.year}: {status}",
            "\n".join(details) or "Nothing to do.",
            to=args.notify_inbox,
        )
    except Exception as exc:  # must not replace the outcome of the run
        print(f"Warning: could not send the {status} notification: {exc}", file=sys.stderr)


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.skip_climate and not args.section:
        parser.error("--section is required unless --skip-climate is set")

    if args.dry_run:
        run(args, Report())
        return

    report = Report()
    try:
        run(args, report)
    except BaseException as exc:  # includes Ctrl+C
        notify(args, False, report.lines() + [f"Error: {type(exc).__name__}: {exc}"[:2000]])
        raise
    notify(args, True, report.lines())


def run(args: argparse.Namespace, report: Report) -> None:
    reservations = load_reservations(args.db_path)
    period = (args.year, args.month)
    label = f"{args.month:02d}/{args.year}"

    # Everything is validated before the first browser opens.
    pending = []
    if not args.skip_aade:
        for reservation in reservations:
            checkout = _parse_date(reservation["checkout"])
            if (checkout.year, checkout.month) != period:
                continue
            if reservation.get("aade_declared_at") and not args.redeclare:
                report.stay(reservation, "ALREADY DECLARED")
                print(f"Already declared: {reservation.get('reservation_id')}")
                continue
            try:
                stay_dates(reservation)
                data = declaration_data(reservation, args.payment_method)
            except ValueError as exc:
                report.stay(reservation, "FAILED", str(exc))
                print(exc, file=sys.stderr)
                continue
            report.stay(reservation, "NOT ATTEMPTED")
            pending.append((reservation, data))
        print(f"AADE declarations for checkouts in {label}: {len(pending)}")
        for _, data in pending:
            print(
                f"  {data['reservation_id']}: {data['arrival_date']} - "
                f"{data['departure_date']}, {data['total_rent']} EUR"
            )

    form_values = {}
    if not args.skip_climate:
        total = 0
        print(f"Nights in {label}:")
        for reservation in reservations:
            nights = nights_in_month(reservation, *period)
            if nights:
                total += nights
                report.climate_nights.append(f"{reservation.get('reservation_id')}: {nights} nights")
                print(f"  {reservation.get('reservation_id')}: {nights}")
        print(f"  total: {total}")
        if total:
            report.climate_status = "NOT ATTEMPTED"
            form_values = build_section_fields(
                args.section,
                stars=args.stars,
                size=args.size,
                businesses=args.businesses,
                rooms=args.rooms,
                beds=args.beds,
                used_rooms=args.used_rooms,
                daily_uses=total,
                free_daily_uses=args.free_daily_uses,
            )
        else:
            print("No nights: climate tax form not opened. File a nil declaration manually if needed.")

    if args.dry_run:
        return

    if pending or form_values:
        cfg = _load_credentials_config(args.credentials_file)
        if not cfg.get("username") or not cfg.get("password"):
            raise ValueError(f"username and password are required in {args.credentials_file}")
        if pending:
            declare_stays(pending, cfg, args, report)
        if form_values:
            report.climate_status = "FAILED"
            declare_climate_tax(form_values, cfg, args)
            report.climate_status = "SUCCEEDED"

    if report.failed:
        raise RuntimeError("Some AADE stay declarations failed.")


if __name__ == "__main__":
    main()
