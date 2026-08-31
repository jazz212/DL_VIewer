# -*- coding: utf-8 -*-
"""DL Viewer – compact, resizable UI with embedded calendar."""

import sys
import json
import os
from datetime import datetime, timedelta, date, time
import requests
from icalendar import Calendar

if sys.platform == "win32":
    import ctypes
    # Hide the console window (if any) the moment we start, so launching
    # via a desktop shortcut or Task Scheduler doesn't leave a black
    # cmd/PowerShell window sitting behind the app. Safe no-op if there's
    # no console attached (e.g. already run via pythonw.exe).
    _console_hwnd = ctypes.windll.kernel32.GetConsoleWindow()
    if _console_hwnd:
        SW_HIDE = 0
        ctypes.windll.user32.ShowWindow(_console_hwnd, SW_HIDE)

from PyQt6.QtCore import Qt, QTimer, QThread, pyqtSignal, QDate
from PyQt6.QtGui import QColor, QFont, QPainter, QBrush, QTextCharFormat
from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QInputDialog, QMenu, QFrame, QGraphicsDropShadowEffect,
    QPushButton, QScrollArea, QSizeGrip, QCalendarWidget, QSizePolicy,
    QCheckBox
)

CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config.json")
SUBMITTED_PATH = os.path.join(os.path.dirname(__file__), "submitted.json")
SUBJECTS_PATH = os.path.join(os.path.dirname(__file__), "subjects.json")

# Seeded from the user's actual enrolled courses (SY2627-1T) so the subject
# picker has options from the very first tag, not just after some manual
# typing has built up a history. Edit this list directly if your course
# load changes next term.
KNOWN_SUBJECTS = [
    "Computer Graphics Programming",
    "Euthenics 2",
    "Game Development",
    "Information Assurance and Security (Data Privacy)",
    "IT Capstone Project 2",
    "IT Service Management",
    "Network Technology 2",
    "School Grade Monitoring",
]


def load_config():
    if not os.path.isfile(CONFIG_PATH):
        return {"ics_url": "", "refresh_interval_minutes": 15}
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)

def save_config(cfg):
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)

def load_submitted():
    """Returns the set of event IDs the user has marked as submitted."""
    if not os.path.isfile(SUBMITTED_PATH):
        return set()
    try:
        with open(SUBMITTED_PATH, "r", encoding="utf-8") as f:
            return set(json.load(f))
    except (json.JSONDecodeError, OSError):
        return set()

def save_submitted(ids):
    with open(SUBMITTED_PATH, "w", encoding="utf-8") as f:
        json.dump(sorted(ids), f, indent=2)

def load_subjects():
    """Returns {event_uid: subject_name} — manually tagged by the user,
    since the eLMS ICS feed doesn't include course/subject info on
    assignment deadline events at all (confirmed by inspecting the raw
    feed: SUMMARY/DESCRIPTION/CATEGORIES are all empty or unrelated)."""
    if not os.path.isfile(SUBJECTS_PATH):
        return {}
    try:
        with open(SUBJECTS_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}

def save_subjects(subjects):
    with open(SUBJECTS_PATH, "w", encoding="utf-8") as f:
        json.dump(subjects, f, indent=2, ensure_ascii=False)

def event_id(ev):
    """Stable ID for an event. Prefers the calendar's own UID field, which
    is guaranteed unique per event by the ICS spec. Falls back to
    summary+deadline+location only if a feed is somehow missing UIDs —
    that fallback can collide when two different subjects share an
    identical title and identical due time, which is the bug UID avoids."""
    if ev.get('uid'):
        return ev['uid']
    return f"{ev['summary']}|{ev['end'].isoformat()}|{ev.get('location', '')}"

class HeaderControls(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.parent_win = parent
        self._maximized = False
        self.setFixedHeight(30)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(4)

        drag_label = QLabel(" ")
        drag_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(drag_label)

        btn_min = QPushButton("—")
        btn_min.setFixedSize(16, 16)
        btn_min.setStyleSheet("background: transparent; border: none; color: white;")
        btn_min.clicked.connect(self.parent_win.showMinimized)
        layout.addWidget(btn_min)

        btn_max = QPushButton("▢")
        btn_max.setFixedSize(16, 16)
        btn_max.setStyleSheet("background: transparent; border: none; color: white;")
        btn_max.clicked.connect(self.toggle_max_restore)
        layout.addWidget(btn_max)

        btn_close = QPushButton("✕")
        btn_close.setFixedSize(16, 16)
        btn_close.setStyleSheet("background: transparent; border: none; color: white;")
        btn_close.clicked.connect(QApplication.quit)
        layout.addWidget(btn_close)

        btn_theme = QPushButton("🌙")
        btn_theme.setFixedSize(16, 16)
        btn_theme.setStyleSheet("background: transparent; border: none; color: white;")
        btn_theme.clicked.connect(self.parent_win.toggle_theme)
        layout.addWidget(btn_theme)
        self.setLayout(layout)

    def toggle_max_restore(self):
        if self._maximized:
            self.parent_win.showNormal()
            self._maximized = False
        else:
            self.parent_win.showMaximized()
            self._maximized = True

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.parent_win.drag_pos = event.globalPosition().toPoint() - self.parent_win.frameGeometry().topLeft()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if hasattr(self.parent_win, "drag_pos") and event.buttons() & Qt.MouseButton.LeftButton:
            self.parent_win.move(event.globalPosition().toPoint() - self.parent_win.drag_pos)
            event.accept()
        else:
            super().mouseMoveEvent(event)

class CalendarWidget(QCalendarWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.setNavigationBarVisible(True)
        self._highlight_fmt = QTextCharFormat()
        self._highlight_fmt.setBackground(QBrush(QColor('#D4AF37')))
        self._highlight_fmt.setForeground(QBrush(QColor('#1C130E')))
        self._highlight_fmt.setFontWeight(QFont.Weight.Bold)
        self._clear_fmt = QTextCharFormat()
        self._highlighted_dates = set()
        self.apply_dark_palette()

    def apply_light_palette(self):
        self.setStyleSheet(
            "QCalendarWidget { background: #ffffff; color: #2d3748; border: 1px solid #e2e8f0; border-radius: 8px; }"
            "QCalendarWidget QToolButton { background: #f7fafc; color: #2d3748; }"
            "QCalendarWidget QMenu { background: #f7fafc; color: #2d3748; }"
            "QCalendarWidget QWidget#qt_calendar_navigationbar { background: #f7fafc; }"
        )

    def apply_dark_palette(self):
        self.setStyleSheet(
            "QCalendarWidget { background: #2d3748; color: #e2e8f0; border: 1px solid #4b5563; border-radius: 8px; }"
            "QCalendarWidget QToolButton { background: #1f2937; color: #e2e8f0; }"
            "QCalendarWidget QMenu { background: #1f2937; color: #e2e8f0; }"
            "QCalendarWidget QWidget#qt_calendar_navigationbar { background: #1f2937; }"
            "QCalendarWidget QTableView { color: #e2e8f0; background-color: #2d3748; selection-background-color: #4a5568; }"
        )

    def highlight_dates(self, dates):
        for d in getattr(self, "_highlighted_dates", set()):
            self.setDateTextFormat(d, self._clear_fmt)
        for d in dates:
            self.setDateTextFormat(d, self._highlight_fmt)
        self._highlighted_dates = set(dates)

class FetchThread(QThread):
    fetched = pyqtSignal(list)
    error = pyqtSignal(str)

    def __init__(self, url):
        super().__init__()
        self.url = url

    def run(self):
        try:
            r = requests.get(self.url, timeout=15)
            r.raise_for_status()
            cal = Calendar.from_ical(r.content)
            events = []
            now = datetime.now()
            for comp in cal.walk():
                if comp.name != "VEVENT":
                    continue
                dtend = comp.get('DTEND')
                if not dtend:
                    continue
                end = dtend.dt
                if isinstance(end, datetime):
                    if end.tzinfo is not None:
                        end = end.astimezone().replace(tzinfo=None)
                elif isinstance(end, date):
                    end = datetime.combine(end, time(23, 59, 59))
                else:
                    continue
                if end < now:
                    continue
                events.append({
                    'summary': str(comp.get('SUMMARY', 'No title')),
                    'location': str(comp.get('LOCATION', comp.get('DESCRIPTION', ''))),
                    'end': end,
                    'uid': str(comp.get('UID', '')) or None,
                    'subject': None,  # eLMS's ICS feed doesn't include this;
                                       # subjects are tagged manually in the UI
                })
            events.sort(key=lambda e: e['end'])
            self.fetched.emit(events)
        except Exception as exc:
            self.error.emit(str(exc))

class CardWidget(QFrame):
    def __init__(self, event, is_submitted=False, on_toggle_submitted=None,
                 subject=None, on_edit_subject=None, parent=None):
        super().__init__(parent)
        self.event = event
        self.is_submitted = is_submitted
        self.on_toggle_submitted = on_toggle_submitted
        self.subject = subject
        self.on_edit_subject = on_edit_subject
        self.setAutoFillBackground(True)

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(8)
        shadow.setOffset(2, 2)
        shadow.setColor(QColor(0, 0, 0, 50))
        self.setGraphicsEffect(shadow)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)

        top_row = QHBoxLayout()
        self.title_label = QLabel(event['summary'])
        self.title_label.setFont(QFont('Segoe UI', 9, QFont.Weight.Bold))
        self.title_label.setWordWrap(True)
        top_row.addWidget(self.title_label, 1)

        self.submitted_check = QCheckBox("Submitted")
        self.submitted_check.setChecked(is_submitted)
        self.submitted_check.stateChanged.connect(self._handle_toggle)
        top_row.addWidget(self.submitted_check, 0, Qt.AlignmentFlag.AlignRight)
        layout.addLayout(top_row)

        # Subject is user-tagged, not from the feed (eLMS's ICS export
        # doesn't attach a course/subject to assignment events at all —
        # confirmed by inspecting the raw feed). Shown as a small clickable
        # badge; click to set or change it.
        self.subject_btn = QPushButton(subject if subject else "+ Subject")
        self.subject_btn.setFlat(True)
        self.subject_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.subject_btn.clicked.connect(self._handle_edit_subject)
        self.subject_btn.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.subject_btn, 0, Qt.AlignmentFlag.AlignLeft)

        self.details_label = QLabel(event['location'])
        self.details_label.setWordWrap(True)
        # elide instead of hard-clipping if it's still too long for the card
        self.details_label.setMaximumHeight(40)
        layout.addWidget(self.details_label)

        remaining = self.format_remaining(event['end'])
        self.time_label = QLabel(remaining)
        layout.addWidget(self.time_label)

        if not is_submitted and event['end'] - datetime.now() < timedelta(hours=24):
            badge = QLabel("URGENT")
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setStyleSheet("background-color: #C0392B; color: white; border-radius: 4px; padding: 2px 4px; font-weight: bold;")
            layout.addWidget(badge)

        # was a hard 90px cap that clipped long titles/locations mid-word;
        # let the layout size to content instead and cap via minimum for consistency
        self.setMinimumHeight(70)

    def _handle_toggle(self, state):
        self.is_submitted = (state == Qt.CheckState.Checked.value)
        if self.on_toggle_submitted:
            self.on_toggle_submitted(self.event, self.is_submitted)

    def _handle_edit_subject(self):
        if self.on_edit_subject:
            self.on_edit_subject(self.event)

    def format_remaining(self, end_dt):
        now = datetime.now()
        delta = end_dt - now
        if delta.days == 0:
            hours = delta.seconds // 3600
            minutes = (delta.seconds % 3600) // 60
            return f"Due in {hours}h {minutes}m" if hours else f"Due in {minutes}m"
        if delta.days == 1:
            return f"Due Tomorrow at {end_dt.strftime('%I:%M %p')}"
        return f"Due in {delta.days} days"

    def apply_theme(self, is_dark: bool):
        if is_dark:
            bg_color = '#2d3748'
            border = '1px solid #4a5568'
            text_color = '#e2e8f0'
            subtext_color = '#a0aec0'
        else:
            bg_color = '#ffffff'
            border = '1px solid #e2e8f0'
            text_color = '#1a202c'
            subtext_color = '#4a5568'

        # Submitted cards get a green-tinted border and dimmed/struck-through
        # title so it reads as "done" at a glance without hiding it entirely.
        if self.is_submitted:
            border = '1px solid #27ae60'
            title_style = f"color: {subtext_color}; text-decoration: line-through; border: none;"
        else:
            title_style = f"color: {text_color}; border: none;"

        self.setStyleSheet(f"background-color: {bg_color}; border-radius: 6px; border: {border};")
        self.title_label.setStyleSheet(title_style)
        self.details_label.setStyleSheet(f"color: {subtext_color}; border: none;")
        self.time_label.setStyleSheet(f"color: {subtext_color}; border: none;")
        self.submitted_check.setStyleSheet(f"color: {subtext_color};")

        if self.subject:
            self.subject_btn.setStyleSheet(
                "background-color: #6c5ce7; color: white; border-radius: 4px; "
                "padding: 1px 6px; font-size: 10px; font-weight: bold; border: none;"
            )
        else:
            # Unset state: a subtler dashed hint so it doesn't compete
            # visually with tagged cards, but still reads as clickable.
            dashed = '#718096' if is_dark else '#a0aec0'
            self.subject_btn.setStyleSheet(
                f"color: {dashed}; border: 1px dashed {dashed}; border-radius: 4px; "
                "padding: 1px 6px; font-size: 10px;"
            )

class OverlayWindow(QWidget):
    def __init__(self):
        super().__init__()
        # Was Qt.WindowType.Tool, which has no taskbar entry — that's what
        # caused the broken/ghosted look on minimize (Tool windows aren't
        # designed to minimize like normal windows) and made alt-tab skip
        # it entirely. FramelessWindowHint keeps the custom header/border,
        # but dropping Tool + keeping a normal Window type gives it a
        # taskbar entry, working minimize/restore, and alt-tab support.
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setWindowTitle("DL Viewer")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(1200, 800)
        self.setMinimumSize(900, 600)
        self.drag_pos = None
        self.config = load_config()
        self._events_by_date = {}
        self._all_events = []
        self.is_dark = True
        self.thread = None  # holds the in-flight FetchThread, if any
        self.last_updated = None
        self.submitted_ids = load_submitted()
        self.subjects = load_subjects()
        self._last_displayed_events = []
        self._last_empty_message = "No upcoming deadlines."

        self.build_ui()
        self.apply_theme()
        self.start_fetch()
        self.setup_timer()

    def toggle_theme(self):
        self.is_dark = not self.is_dark
        self.apply_theme()

    def apply_theme(self):
        if self.is_dark:
            sidebar_bg = '#1a202c'
            self.calendar.apply_dark_palette()
        else:
            sidebar_bg = '#f7fafc'
            self.calendar.apply_light_palette()

        self.sidebar.setStyleSheet(f"background-color: {sidebar_bg};")
        status_color = '#a0aec0' if self.is_dark else '#4a5568'
        self.status_label.setStyleSheet(f"color: {status_color}; font-size: 11px;")

        for i in range(self.cards_layout.count()):
            w = self.cards_layout.itemAt(i).widget()
            if hasattr(w, 'apply_theme'):
                w.apply_theme(self.is_dark)

    def build_ui(self):
        root_layout = QHBoxLayout(self)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        self.setLayout(root_layout)

        # Left Sidebar
        self.sidebar = QFrame(self)
        self.sidebar.setFixedWidth(220)
        sidebar_layout = QVBoxLayout(self.sidebar)
        sidebar_layout.setContentsMargins(16, 32, 16, 16)
        sidebar_layout.setSpacing(12)

        title_label = QLabel("Deadlines")
        title_label.setStyleSheet("font-weight: bold; font-size: 16px;")
        sidebar_layout.addWidget(title_label)

        self.status_label = QLabel("Not yet fetched")
        self.status_label.setWordWrap(True)
        sidebar_layout.addWidget(self.status_label)
        sidebar_layout.addSpacing(12)

        self.show_all_btn = QPushButton("Show All Deadlines")
        self.show_all_btn.setFlat(True)
        self.show_all_btn.setStyleSheet("text-align: left; padding: 10px; font-size: 14px; font-weight: bold;")
        self.show_all_btn.clicked.connect(self.show_all)
        sidebar_layout.addWidget(self.show_all_btn)

        refresh_btn = QPushButton("Refresh Now")
        refresh_btn.setFlat(True)
        refresh_btn.setStyleSheet("text-align: left; padding: 10px; font-size: 14px;")
        refresh_btn.clicked.connect(self.start_fetch)
        sidebar_layout.addWidget(refresh_btn)

        sidebar_layout.addStretch()
        root_layout.addWidget(self.sidebar)

        # Right Main Area
        right_container = QWidget(self)
        right_layout = QVBoxLayout(right_container)
        right_layout.setContentsMargins(16, 12, 16, 16)
        right_layout.setSpacing(16)
        root_layout.addWidget(right_container, 1)

        header = HeaderControls(self)
        right_layout.addWidget(header)

        self.calendar = CalendarWidget(self)
        self.calendar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.calendar.setMaximumHeight(320)
        self.calendar.selectionChanged.connect(self.on_calendar_selection)
        right_layout.addWidget(self.calendar)

        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet("border: none; background: transparent;")
        self.scroll_container = QWidget()
        self.scroll_container.setStyleSheet("background: transparent;")
        self.cards_layout = QVBoxLayout(self.scroll_container)
        self.cards_layout.setSpacing(12)
        self.cards_layout.setContentsMargins(0, 0, 0, 0)
        self.scroll.setWidget(self.scroll_container)
        right_layout.addWidget(self.scroll)

        right_layout.setStretch(0, 0)
        right_layout.setStretch(1, 0)
        right_layout.setStretch(2, 1)

        grip = QSizeGrip(self)
        grip.setFixedSize(16, 16)
        grip_layout = QHBoxLayout()
        grip_layout.addStretch()
        grip_layout.addWidget(grip)
        right_layout.addLayout(grip_layout)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect()
        painter.setBrush(QColor('#1a202c') if self.is_dark else QColor('#f1f5f9'))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(rect, 0, 0)
        super().paintEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.drag_pos and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self.drag_pos)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        refresh = menu.addAction("Refresh Deadlines")
        set_url = menu.addAction("Set eLMS ICS Feed URL")
        quit_act = menu.addAction("Quit")
        act = menu.exec(event.globalPos())
        if act == refresh:
            self.start_fetch()
        elif act == set_url:
            self.prompt_url()
        elif act == quit_act:
            QApplication.quit()

    def prompt_url(self):
        url, ok = QInputDialog.getText(self, "Set eLMS ICS URL", "ICS Feed URL:", text=self.config.get('ics_url', ''))
        if ok:
            self.config['ics_url'] = url.strip()
            save_config(self.config)
            self.start_fetch()

    def setup_timer(self):
        interval = self.config.get('refresh_interval_minutes', 15) * 60 * 1000
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.start_fetch)
        self.timer.start(interval)

    def clear_cards(self):
        self.scroll.setUpdatesEnabled(False)
        while self.cards_layout.count():
            item = self.cards_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.setParent(None)
                widget.deleteLater()
        self.scroll.setUpdatesEnabled(True)

    def start_fetch(self):
        # Guard against overlapping fetches: if a thread is already running,
        # don't spin up a second one and clobber the reference (was a crash
        # risk when refresh timer fired mid-fetch, or refresh was spammed).
        try:
            if self.thread is not None and self.thread.isRunning():
                self.status_label.setText("Fetch already in progress…")
                return
        except RuntimeError:
            # C++ object already gone (race between finished/deleteLater
            # and this check) — treat as "no thread running" and continue.
            self.thread = None

        url = self.config.get('ics_url', '').strip()
        self.clear_cards()
        if not url:
            placeholder = QLabel("Right‑click → 'Set eLMS ICS Feed URL' to begin tracking.")
            placeholder.setStyleSheet(f"color: {'#e2e8f0' if self.is_dark else '#1f2937'}; font-style: italic;")
            placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
            placeholder.setWordWrap(True)
            self.cards_layout.addWidget(placeholder)
            return

        self.status_label.setText("Fetching…")
        self.thread = FetchThread(url)
        self.thread.fetched.connect(self.handle_events)
        self.thread.error.connect(self.show_error)
        self.thread.finished.connect(self.thread.deleteLater)
        # Also drop our own Python reference once it's done — deleteLater
        # only destroys the C++ object; self.thread would still point at
        # the now-dead wrapper, and calling .isRunning() on it later
        # raises "wrapped C/C++ object ... has been deleted".
        self.thread.finished.connect(self._clear_thread_ref)
        self.thread.start()

    def _clear_thread_ref(self):
        self.thread = None

    def handle_events(self, events):
        self._all_events = events
        self._events_by_date.clear()
        for ev in events:
            ev_date = ev['end'].date()
            self._events_by_date.setdefault(ev_date, []).append(ev)
        qdates = {QDate(d.year, d.month, d.day) for d in self._events_by_date}
        self.calendar.highlight_dates(qdates)
        self.last_updated = datetime.now()
        self.status_label.setText(f"Updated {self.last_updated.strftime('%I:%M %p')}")
        self.populate_cards(events)

    def show_all(self):
        self.populate_cards(self._all_events)

    def handle_submitted_toggle(self, event, is_submitted):
        eid = event_id(event)
        if is_submitted:
            self.submitted_ids.add(eid)
        else:
            self.submitted_ids.discard(eid)
        save_submitted(self.submitted_ids)

    def handle_edit_subject(self, event):
        eid = event_id(event)
        current = self.subjects.get(eid, "")
        # Offer previously-used subjects plus the seeded course list as a
        # dropdown (editable, so typing something new still works).
        existing = sorted(set(self.subjects.values()) | set(KNOWN_SUBJECTS))
        start_index = existing.index(current) if current in existing else 0
        text, ok = QInputDialog.getItem(
            self, "Set Subject",
            f"Subject for:\n{event['summary']}",
            existing, start_index, editable=True
        )
        if not ok:
            return
        text = text.strip()
        if text:
            self.subjects[eid] = text
        else:
            self.subjects.pop(eid, None)
        save_subjects(self.subjects)
        # Refresh whatever's currently on screen so the badge updates
        # immediately instead of needing a manual refresh.
        self.populate_cards(self._last_displayed_events, self._last_empty_message)

    def populate_cards(self, events, empty_message="No upcoming deadlines."):
        self._last_displayed_events = events
        self._last_empty_message = empty_message
        self.clear_cards()
        self.scroll.setUpdatesEnabled(False)
        if not events:
            placeholder = QLabel(empty_message)
            placeholder.setStyleSheet(f"color: {'#e2e8f0' if self.is_dark else '#1f2937'};")
            placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
            placeholder.setWordWrap(True)
            self.cards_layout.addWidget(placeholder)
            self.scroll.setUpdatesEnabled(True)
            return

        now = datetime.now()
        urgent, a_little, not_urgent = [], [], []
        for ev in events:
            days = (ev['end'] - now).days
            if days <= 3: urgent.append(ev)
            elif 4 <= days <= 7: a_little.append(ev)
            else: not_urgent.append(ev)

        def add_section(title, ev_list, color_hex):
            if not ev_list: return
            header = QLabel(title)
            header.setStyleSheet(f"color: {color_hex}; font-weight: bold; margin-top: 12px;")
            self.cards_layout.addWidget(header)
            for ev in ev_list:
                card = CardWidget(
                    ev,
                    is_submitted=event_id(ev) in self.submitted_ids,
                    on_toggle_submitted=self.handle_submitted_toggle,
                    subject=self.subjects.get(event_id(ev)),
                    on_edit_subject=self.handle_edit_subject,
                )
                card.apply_theme(self.is_dark)
                self.cards_layout.addWidget(card)

        add_section("Urgent (≤3 days)", urgent, "#e74c3c")
        add_section("A Little Urgent (4‑7 days)", a_little, "#f39c12")
        add_section("Not Urgent (>7 days)", not_urgent, "#27ae60")

        self.cards_layout.addStretch()
        self.scroll.setUpdatesEnabled(True)

    def on_calendar_selection(self):
        qdate = self.calendar.selectedDate()
        selected = date(qdate.year(), qdate.month(), qdate.day())
        day_events = self._events_by_date.get(selected, [])
        self.populate_cards(
            day_events,
            empty_message=f"Nothing due on {selected.strftime('%b %d')}."
        )

    def show_error(self, msg):
        self.clear_cards()
        err = QLabel(f"Error loading feed: {msg}")
        err.setStyleSheet("color: #e74c3c;")
        err.setWordWrap(True)
        self.cards_layout.addWidget(err)
        self.status_label.setText("Fetch failed")

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    win = OverlayWindow()
    win.show()
    sys.exit(app.exec())