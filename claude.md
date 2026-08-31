# Enterprise Development Standards & Protocol (`CLAUDE.md`)

## Core Operational Directive: Autonomous Quality & Self-Correction Loop

- **Zero-Failure Mandate:** You must strictly ensure that generated code runs cleanly without syntax errors, missing attributes, or runtime crashes before presenting it to the user.
- **Autonomous Execution Loop:** Whenever an error occurs during execution or code modification:
  1. Inspect the stack trace, root cause, and standard error output completely.
  2. Perform a systematic root-cause analysis without repeating previously failed patterns or applying superficial patches.
  3. Modify `main.py` directly and execute the script in a test loop until the process launches cleanly and runs error-free.
  4. Only complete the interaction once all runtime errors and layout regressions are fully resolved.

---

## Technical Stack & Architecture

- **Language:** Python 3.12+
- **GUI Framework:** PyQt6 (Strict compliance required; no deprecated PyQt5 methods)
- **Data Parsing:** `icalendar`, `requests`, `datetime`
- **Target Platform:** Windows 10/11

---

## Mandatory Framework & Code Guidelines

### 1. PyQt6 Modern API Rules

- **High-DPI Attributes:** Never call deprecated attributes on `QApplication` or `Qt.ApplicationAttribute`. Specifically, DO NOT use:
  - `AA_EnableHighDpiScaling`
  - `AA_UseHighDpiPixmaps`
  - `devicePixelRatioF()` (Use `app.devicePixelRatio()` or `QGuiApplication.primaryScreen().devicePixelRatio()` if screen metrics are needed).
- **Pixel Scaling:** Pass standard integer values directly to layout parameters and `self.resize()`. Avoid custom scaling functions that query deprecated application methods.

### 2. Defensive Date & Time Handling

- **Type Normalization:** ICS feeds return both `datetime.date` (all-day events) and `datetime.datetime` (time-bound events). You MUST normalize all incoming dates into naive `datetime.datetime` objects before performing comparisons (`<`, `>`) or sorting operations.
- **Timezone Awareness:** Strip timezone metadata cleanly using `dt.astimezone().replace(tzinfo=None)` or maintain explicit naive datetimes throughout the parsing pipeline to prevent `TypeError: can't compare offset-naive and offset-aware datetimes`.

### 3. UI/UX & Layout Architecture

- **Window Controls & Structure:**
  - Header: Frameless window with custom title bar supporting drag functionality and interactive Minimize, Maximize/Restore, and Close buttons.
  - Sizing: Default dimensions set to `380x650` with a minimum window size of `320x450`.
- **Card Container:** Wrap the assignment list inside a `QScrollArea` to ensure cards scale smoothly without forcing window overflow or pushing UI components off-screen.
- **Embedded Calendar View:**
  - Include a styled `QCalendarWidget` anchored at the bottom of the layout.
  - Apply custom `QTextCharFormat` highlights (bold/colored indicator) on calendar dates matching active assignment due dates.

---

## Project Execution Commands

```bash
# Install Project Dependencies
pip install -r requirements.txt

# Run Desktop Application
python main.py

# Windows Batch Launcher
.\run.bat
```

# Senior Software Engineering Directives (`CLAUDE.md`)

## 1. Defensive UI Programming (Zero-Crash Policy)

- **Attribute Verification:** Never call custom methods on dynamically iterated child widgets without strict `hasattr(widget, 'method_name')` checks.
- **Safe Type Casting:** Use `isinstance()` when iterating through Qt layout items to ensure the widget is the correct class before manipulating it.
- **Graceful Degradation:** If an external feed fails, a file is missing, or a UI component lacks a method, catch the exception and log a warning to stdout instead of crashing the main Qt event loop.

## 2. Automated Error Detection & Validation Loop

- You must act as your own QA tester. Before stating a task is complete, you MUST execute a dry run.
- **Validation Command:** Automatically run `python main.py` in the terminal after any modification.
- **Traceback Parsing:** If a stack trace is output to the terminal, you must immediately parse the `TypeError`, `AttributeError`, or `ValueError`, apply a structural fix, and re-run.
- **Autonomous Resolution:** Do not ask for permission to fix your own syntax or logic errors; loop the execution until the application runs cleanly.

## 3. Strict PyQt6 Code Standards

- **Type Hinting:** Enforce strict Python type hints on all class initializations and methods.
- **Signal Safety:** Connect Qt signals using explicit method references, ensuring target methods exist prior to connection.
- **State Management:** Assign parent widgets (`self`) explicitly to prevent Python's garbage collection from destroying dynamic UI elements prematurely.
