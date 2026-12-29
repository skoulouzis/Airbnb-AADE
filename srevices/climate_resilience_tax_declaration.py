from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

try:
    from selenium import webdriver
    from selenium.common.exceptions import (
        ElementClickInterceptedException,
        ElementNotInteractableException,
        InvalidElementStateException,
        StaleElementReferenceException,
        TimeoutException,
    )
    from selenium.webdriver.chrome.options import Options as ChromeOptions
    from selenium.webdriver.common.by import By
    from selenium.webdriver.remote.webdriver import WebDriver
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.webdriver.support.ui import WebDriverWait
except ImportError:  # pragma: no cover
    webdriver = None
    TimeoutException = RuntimeError  # type: ignore[assignment]
    StaleElementReferenceException = RuntimeError  # type: ignore[assignment]
    InvalidElementStateException = RuntimeError  # type: ignore[assignment]
    ElementClickInterceptedException = RuntimeError  # type: ignore[assignment]
    ElementNotInteractableException = RuntimeError  # type: ignore[assignment]
    ChromeOptions = None
    By = None
    WebDriver = Any
    EC = None
    WebDriverWait = None

# The protected obligations page URL.
DECLARATION_URL = (
    "https://www1.aade.gr/taxisnet/other/protected/"
    "displayLiabilitiesForYear.htm?declarationType=otherAppH6"
)

# ── Status constants (as they appear in the Greek AADE page) ──────────────────
STATUS_SUBMITTED = "Έχει Υποβληθεί Δήλωση"
STATUS_NOT_SUBMITTED = "Δεν έχει υποβληθεί δήλωση"
STATUS_PENDING = "Υπάρχει δήλωση σε εκκρεμότητα"


@dataclass
class PeriodObligation:
    """A single row from the TAXISnet obligations table.

    Attributes:
        period_label:  Human-readable period, e.g. ``"1ος Μήνας 2026"``.
        date_range:    Calendar range string, e.g. ``"01/01/2026 - 31/01/2026"``.
        date_start:    Start date part, e.g. ``"01/01/2026"``.
        date_end:      End date part, e.g. ``"31/01/2026"``.
        status:        Raw status text from the page.
        can_submit:    True when the period has a "Υποβολή" action button.
        can_edit:      True when the period has an "Επεξεργασία Δηλώσεων" button.
    """

    period_label: str
    date_range: str
    date_start: str
    date_end: str
    status: str
    can_submit: bool
    can_edit: bool

    @property
    def is_submitted(self) -> bool:
        return STATUS_SUBMITTED in self.status

    @property
    def is_pending(self) -> bool:
        return STATUS_PENDING in self.status

    @property
    def is_not_submitted(self) -> bool:
        return STATUS_NOT_SUBMITTED in self.status


class ClimateResilienceResidenceTaxDeclaration:
    """Automate the Climate Resilience Residence Tax declaration flow.

    This service logs in to TAXISnet, lands on the obligations table at::

        https://www1.aade.gr/taxisnet/other/protected/
        displayLiabilitiesForYear.htm?declarationType=otherAppH6

    and provides methods to read the table and trigger submission / editing
    for any monthly period.

    Usage example::

        with ClimateResilienceResidenceTaxDeclaration.from_credentials_file(
            "aade_credentials_secret.json",
            headless=False,
            screenshots_enabled=True,
        ) as svc:
            svc.open_declaration_page()          # login + wait for table
            obligations = svc.get_obligations()  # parse the table
            for ob in obligations:
                print(ob.period_label, ob.status)
            # Submit the first period that has not been submitted yet:
            svc.submit_declaration_for_period("02/2026")

    Notes:
    - TAXISnet may show a captcha or MFA step that requires manual interaction.
      Keep ``headless=False`` (the default) so you can intervene when needed.
    - Enable debug screenshots by passing ``screenshots_enabled=True``.
    """

    DECLARATION_URL = DECLARATION_URL

    def __init__(
        self,
        *,
        headless: bool = False,
        timeout_seconds: int = 30,
        screenshots_enabled: bool = False,
        screenshots_dir: str = "aade_screenshots",
        username: str | None = None,
        password: str | None = None,
    ) -> None:
        if (
            webdriver is None
            or ChromeOptions is None
            or WebDriverWait is None
            or By is None
            or EC is None
        ):
            raise ImportError(
                "Selenium is required. Install dependencies with: pip install -r requirements.txt"
            )
        self.username = username
        self.password = password
        self.timeout_seconds = timeout_seconds
        self.screenshots_enabled = screenshots_enabled
        self.screenshots_dir = Path(screenshots_dir)
        if self.screenshots_enabled:
            self.screenshots_dir.mkdir(parents=True, exist_ok=True)
        self.driver = self._build_driver(headless=headless)
        self.wait = WebDriverWait(self.driver, timeout_seconds)

    # ── Driver / lifecycle ────────────────────────────────────────────────────

    def _build_driver(self, *, headless: bool) -> WebDriver:
        options = ChromeOptions()
        if headless:
            options.add_argument("--headless=new")
        options.add_argument("--window-size=1600,1000")
        options.add_argument("--disable-gpu")
        options.add_argument("--no-sandbox")
        return webdriver.Chrome(options=options)

    def close(self) -> None:
        """Quit the browser."""
        self.driver.quit()

    def __enter__(self) -> "ClimateResilienceResidenceTaxDeclaration":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    # ── Screenshots ───────────────────────────────────────────────────────────

    def _take_screenshot(self, step_name: str) -> str | None:
        if not self.screenshots_enabled:
            return None
        safe_name = re.sub(r"[^a-zA-Z0-9._-]+", "_", step_name).strip("_") or "step"
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        output_path = self.screenshots_dir / f"{timestamp}_{safe_name}.png"
        self.driver.save_screenshot(str(output_path))
        return str(output_path)

    # ── Element helpers ───────────────────────────────────────────────────────

    def _first_visible(self, selectors: Iterable[tuple[str, str]]):
        """Return the first visible element matching any of the provided selectors."""
        selector_list = list(selectors)
        per_timeout = max(3, min(8, self.timeout_seconds // 3))
        for by, value in selector_list:
            try:
                return WebDriverWait(self.driver, per_timeout).until(
                    EC.visibility_of_element_located((by, value))
                )
            except TimeoutException:
                continue
        self._take_screenshot("error_visible_selector_not_found")
        raise TimeoutException(
            f"No visible element matched selectors: {selector_list}"
        )

    def _first_clickable(self, selectors: Iterable[tuple[str, str]]):
        """Return the first clickable element matching any of the provided selectors."""
        selector_list = list(selectors)
        per_timeout = max(3, min(8, self.timeout_seconds // 3))
        for by, value in selector_list:
            try:
                return WebDriverWait(self.driver, per_timeout).until(
                    EC.element_to_be_clickable((by, value))
                )
            except TimeoutException:
                continue
        self._take_screenshot("error_clickable_selector_not_found")
        raise TimeoutException(
            f"No clickable element matched selectors: {selector_list}"
        )

    # ── Login ─────────────────────────────────────────────────────────────────

    def login(self, username: str | None = None, password: str | None = None) -> None:
        """Navigate to the declaration URL, complete TAXISnet login and wait
        until the obligations table has loaded.

        Args:
            username: TAXISnet username (AFM). Falls back to ``self.username``.
            password: TAXISnet password. Falls back to ``self.password``.
        """
        _username = username or self.username or ""
        _password = password or self.password or ""

        print(
            f"[ClimateResilienceResidenceTaxDeclaration] Navigating to: {self.DECLARATION_URL}"
        )
        self.driver.get(self.DECLARATION_URL)
        self._take_screenshot("navigated_to_declaration_url")

        # TAXISnet redirects to its login page when the session is unauthenticated.
        print("[ClimateResilienceResidenceTaxDeclaration] Waiting for login form …")
        username_input = self._first_visible(
            [
                (By.ID, "username"),
                (By.CSS_SELECTOR, "input[name='username']"),
                (By.CSS_SELECTOR, "input[id*='username']"),
                (By.CSS_SELECTOR, "input[type='text']"),
            ]
        )
        username_input.clear()
        username_input.send_keys(_username)
        self._take_screenshot("filled_username")

        password_input = self._first_visible(
            [
                (By.ID, "password"),
                (By.CSS_SELECTOR, "input[name='password']"),
                (By.CSS_SELECTOR, "input[id*='password']"),
                (By.CSS_SELECTOR, "input[type='password']"),
            ]
        )
        password_input.clear()
        password_input.send_keys(_password)
        self._take_screenshot("filled_password")

        self._first_clickable(
            [
                (By.CSS_SELECTOR, "button[name='btn_login']"),
                (By.CSS_SELECTOR, "button[type='submit']"),
                (By.CSS_SELECTOR, "input[type='submit']"),
                (
                    By.XPATH,
                    "//button[contains(., 'Συνδεση') or contains(., 'Σύνδεση') "
                    "or contains(., 'Login') or contains(., 'Είσοδος')]",
                ),
            ]
        ).click()
        self._take_screenshot("clicked_login_button")

        # Wait until the obligations table heading is visible – this confirms
        # both the redirect and the full page render have completed.
        print(
            "[ClimateResilienceResidenceTaxDeclaration] "
            "Waiting for obligations table …"
        )
        self._wait_for_obligations_table()
        self._take_screenshot("obligations_table_loaded")
        print(
            f"[ClimateResilienceResidenceTaxDeclaration] "
            f"Logged in. Current URL: {self.driver.current_url}"
        )

    # ── Obligations table ─────────────────────────────────────────────────────

    def _wait_for_obligations_table(self) -> None:
        """Block until the obligations table is visible on the page."""
        self._first_visible(
            [
                # Table header that contains the page title
                (
                    By.XPATH,
                    "//td[contains(., 'Υποχρεώσεις Φορολογούμενου')]",
                ),
                # Fallback: any data row in the periodic declarations table
                (By.CSS_SELECTOR, "tr.tblRow1, tr.tblRow2"),
            ]
        )

    def get_obligations(self) -> list[PeriodObligation]:
        """Parse the obligations table and return a list of :class:`PeriodObligation`.

        Each entry corresponds to one row in the monthly-periods table shown
        after login.  Call :meth:`open_declaration_page` (or :meth:`login`)
        first so the page is loaded.

        Returns:
            Ordered list of obligations, one per calendar month shown on the page.

        Example::

            obligations = svc.get_obligations()
            not_submitted = [o for o in obligations if o.is_not_submitted]
        """
        rows = self.driver.find_elements(By.CSS_SELECTOR, "tr.tblRow1, tr.tblRow2")
        obligations: list[PeriodObligation] = []

        for row in rows:
            cells = row.find_elements(By.TAG_NAME, "td")
            if len(cells) < 4:
                continue

            period_label = " ".join(cells[0].text.split())
            date_range = " ".join(cells[1].text.split())

            # Parse "DD/MM/YYYY - DD/MM/YYYY" into start / end parts.
            date_parts = [p.strip() for p in date_range.split("-")]
            date_start = date_parts[0] if len(date_parts) >= 1 else ""
            date_end = date_parts[1] if len(date_parts) >= 2 else ""

            status = " ".join(cells[2].text.split())

            action_cell = cells[3]
            action_divs = action_cell.find_elements(By.CSS_SELECTOR, "div.navbtn")
            action_texts = [" ".join(d.text.split()) for d in action_divs]

            can_submit = any("Υποβολή" in t for t in action_texts)
            can_edit = any("Επεξεργασία" in t for t in action_texts)

            obligations.append(
                PeriodObligation(
                    period_label=period_label,
                    date_range=date_range,
                    date_start=date_start,
                    date_end=date_end,
                    status=status,
                    can_submit=can_submit,
                    can_edit=can_edit,
                )
            )

        print(
            f"[ClimateResilienceResidenceTaxDeclaration] "
            f"Found {len(obligations)} obligation row(s)."
        )
        return obligations

    def print_obligations_summary(self) -> None:
        """Print a formatted summary of all obligation rows to stdout."""
        obligations = self.get_obligations()
        print(f"\n{'Period':<22} {'Date Range':<30} {'Status':<42} Actions")
        print("-" * 120)
        for ob in obligations:
            actions: list[str] = []
            if ob.can_submit:
                actions.append("Υποβολή")
            if ob.can_edit:
                actions.append("Επεξεργασία Δηλώσεων")
            print(
                f"{ob.period_label:<22} {ob.date_range:<30} {ob.status:<42} "
                f"{', '.join(actions) or '—'}"
            )
        print()

    # ── Row/button helpers ────────────────────────────────────────────────────

    def _find_obligation_row(self, period_hint: str):
        """Return the ``<tr>`` element whose text contains *period_hint*.

        *period_hint* can be any substring that uniquely identifies the row,
        e.g. ``"02/2026"``, ``"2ος Μήνας"``, ``"01/02/2026"`` etc.
        """
        rows = self.driver.find_elements(By.CSS_SELECTOR, "tr.tblRow1, tr.tblRow2")
        for row in rows:
            if period_hint in row.text:
                return row
        self._take_screenshot(f"error_row_not_found_{period_hint}")
        raise ValueError(
            f"No obligation row found matching hint '{period_hint}'. "
            f"Available rows: {[r.text[:60] for r in rows]}"
        )

    def _click_action_button(self, period_hint: str, button_text: str) -> None:
        """Click the *button_text* navbtn inside the row matching *period_hint*."""
        row = self._find_obligation_row(period_hint)
        action_divs = row.find_elements(By.CSS_SELECTOR, "div.navbtn")
        for div in action_divs:
            if button_text in " ".join(div.text.split()):
                try:
                    div.click()
                except ElementClickInterceptedException:
                    self.driver.execute_script("arguments[0].click();", div)
                return
        self._take_screenshot(f"error_button_{button_text}_not_found")
        raise ValueError(
            f"Button '{button_text}' not found in row for period '{period_hint}'. "
            f"Available buttons: {[' '.join(d.text.split()) for d in action_divs]}"
        )

    # ── High-level actions ────────────────────────────────────────────────────

    def submit_declaration_for_period(self, period_hint: str) -> None:
        """Click the **Υποβολή** (Submit) button for the period matching
        *period_hint*.

        This starts the declaration submission flow for that month.

        Args:
            period_hint: Any substring of the period row that uniquely
                         identifies it, e.g. ``"02/2026"``,
                         ``"2ος Μήνας"``, ``"01/02/2026"``.

        Raises:
            ValueError: If the row or the "Υποβολή" button is not found.

        Example::

            svc.submit_declaration_for_period("03/2026")  # March 2026
        """
        print(
            f"[ClimateResilienceResidenceTaxDeclaration] "
            f"Clicking 'Υποβολή' for period matching: {period_hint!r}"
        )
        self._click_action_button(period_hint, "Υποβολή")
        self._take_screenshot(f"clicked_submit_{period_hint}")

    def edit_declarations_for_period(self, period_hint: str) -> None:
        """Click the **Επεξεργασία Δηλώσεων** button for the period matching
        *period_hint*.

        Use this for months that already have a submitted or draft declaration.

        Args:
            period_hint: Any substring of the period row that uniquely
                         identifies it, e.g. ``"01/2026"``,
                         ``"1ος Μήνας"``, ``"01/01/2026"``.

        Raises:
            ValueError: If the row or the "Επεξεργασία" button is not found.

        Example::

            svc.edit_declarations_for_period("01/2026")  # January 2026
        """
        print(
            f"[ClimateResilienceResidenceTaxDeclaration] "
            f"Clicking 'Επεξεργασία Δηλώσεων' for period matching: {period_hint!r}"
        )
        self._click_action_button(period_hint, "Επεξεργασία")
        self._take_screenshot(f"clicked_edit_{period_hint}")

    # ── Main entry point ──────────────────────────────────────────────────────

    def open_declaration_page(
        self,
        username: str | None = None,
        password: str | None = None,
    ) -> None:
        """Log in and wait for the Climate Resilience Residence Tax obligations
        table to finish loading.

        This is the recommended first call after constructing the service.
        Credentials fall back to those provided at construction time, and then
        to ``aade_credentials_secret.json`` in the project root.

        Args:
            username: TAXISnet username (AFM).
            password: TAXISnet password.
        """
        _username = username or self.username
        _password = password or self.password

        if not _username or not _password:
            creds_path = (
                Path(__file__).resolve().parent.parent / "aade_credentials_secret.json"
            )
            if creds_path.exists():
                creds = json.loads(creds_path.read_text())
                _username = _username or creds.get("username")
                _password = _password or creds.get("password")
            else:
                raise ValueError(
                    "No credentials provided and aade_credentials_secret.json not found. "
                    "Pass username/password explicitly or create the credentials file."
                )

        self.login(username=_username, password=_password)

    # ── Convenience factory ───────────────────────────────────────────────────

    @classmethod
    def from_credentials_file(
        cls,
        credentials_path: str | Path = "aade_credentials_secret.json",
        **kwargs: Any,
    ) -> "ClimateResilienceResidenceTaxDeclaration":
        """Create an instance pre-loaded with credentials from a JSON file.

        Args:
            credentials_path: Path to a JSON file with ``username`` and
                              ``password`` keys (same format as
                              ``aade_credentials_secret.json``).
            **kwargs: Additional keyword arguments forwarded to ``__init__``.

        Returns:
            A new :class:`ClimateResilienceResidenceTaxDeclaration` instance.

        Example::

            with ClimateResilienceResidenceTaxDeclaration.from_credentials_file(
                "aade_credentials_secret.json",
                headless=False,
                screenshots_enabled=True,
            ) as svc:
                svc.open_declaration_page()
                svc.print_obligations_summary()
                svc.submit_declaration_for_period("02/2026")
        """
        creds = json.loads(Path(credentials_path).read_text())
        return cls(
            username=creds["username"],
            password=creds["password"],
            **kwargs,
        )

