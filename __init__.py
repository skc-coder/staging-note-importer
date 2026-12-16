"""
Anki Desktop entry point for Staging Note Universal Importer.
"""

from __future__ import annotations

from aqt import gui_hooks, mw
from aqt.qt import QAction
from aqt.utils import showInfo, showWarning

from .ingestor import IngestSummary, ensure_staging_notetype, process_staging_notes


def _format_ui_summary(summary: IngestSummary) -> str:
    if summary.fatal_errors:
        return "Staging Note Importer Configuration Error:\n\n" + "\n".join(
            f"• {e}" for e in summary.fatal_errors
        )

    lines = [
        f"Staging Notes Processed: {summary.staging_notes_processed} "
        f"(scanned {summary.staging_notes_scanned})",
        f"Imported: {summary.succeeded}",
        f"Failed: {summary.failed}",
    ]

    if summary.destinations:
        lines.append("\nDestinations:")
        for (deck, nt), count in sorted(summary.destinations.items()):
            lines.append(f"  • {count} card(s) → Deck: {deck} | Note Type: {nt}")

    if summary.errors:
        lines.append("\nErrors (failed blocks kept in Payload):")
        for err in summary.errors[:15]:
            lines.append(f"  • Row {err.row_number}: {err.reason}")
        if len(summary.errors) > 15:
            lines.append(f"  ... and {len(summary.errors) - 15} more.")

    return "\n".join(lines)


def run_staging_import(manual: bool = False) -> None:
    if mw.col is None:
        if manual:
            showWarning("No Anki collection is currently open.")
        return

    config = mw.addonManager.getConfig(__name__) or {}
    summary = process_staging_notes(mw.col, config)

    if summary.succeeded > 0:
        mw.reset()

    if manual:
        showInfo(_format_ui_summary(summary), title="Staging Note Importer")
    else:
        show_popup = bool(config.get("show_popup_on_sync", True))
        if show_popup and (summary.succeeded > 0 or summary.failed > 0 or summary.fatal_errors):
            showInfo(_format_ui_summary(summary), title="Staging Note Importer (Auto-Sync)")


def _on_sync_did_finish() -> None:
    config = mw.addonManager.getConfig(__name__) or {}
    if config.get("auto_run_after_sync", True):
        run_staging_import(manual=False)


def _on_profile_did_open() -> None:
    if mw.col is not None:
        config = mw.addonManager.getConfig(__name__) or {}
        ensure_staging_notetype(mw.col, config)


def _setup_menu() -> None:
    action = QAction("Process Staging Notes", mw)
    action.triggered.connect(lambda: run_staging_import(manual=True))
    mw.form.menuTools.addAction(action)


gui_hooks.profile_did_open.append(_on_profile_did_open)
gui_hooks.sync_did_finish.append(_on_sync_did_finish)
_setup_menu()
