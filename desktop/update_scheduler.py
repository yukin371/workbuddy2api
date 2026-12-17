"""Periodic update checks for the desktop controller."""
from __future__ import annotations

import logging
import sys
import threading

SCHEDULED_CHECK_INTERVAL = 5 * 60 * 60


def run_scheduled_check(controller) -> None:
    """One scheduled tick: only act when auto-update is enabled."""
    if not controller.auto_update_enabled():
        return
    try:
        controller.startup_update_checked = True
        result = controller.updates.check(controller.update_channel())
        latest = result.get("latest")
        if not result.get("available") or not latest or controller.closing.is_set():
            return
        if getattr(sys, "frozen", False):
            controller.tray.notify(f"发现新版本 {latest['tag']}，正在自动更新…")
            controller._install_from_tray(latest)
        else:
            controller.tray.notify(f"发现新版本 {latest['tag']}")
    except Exception:
        logging.exception("Scheduled update check failed")


def start_periodic_updates(controller, interval: float | None = None) -> threading.Thread:
    """Check for updates on a fixed interval while auto-update is enabled."""
    wait = SCHEDULED_CHECK_INTERVAL if interval is None else float(interval)

    def loop():
        while not controller.closing.wait(wait):
            run_scheduled_check(controller)

    thread = threading.Thread(target=loop, name="scheduled-update", daemon=True)
    thread.start()
    return thread
