"""PySide6 desktop chat interface connected to the LOUI runtime."""

from __future__ import annotations

import asyncio
import itertools
import os
import sys
import threading
from pathlib import Path
from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QThread, Signal, Qt
from PySide6.QtGui import QPixmap, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QComboBox,
    QDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QMessageBox,
    QMenu,
    QStyle,
    QSystemTrayIcon,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.intelligence.types import ChatMessage, IntelligenceChunk, IntelligenceRequest
from app.intelligence.personality import LOUI_PERSONALITY
from app.memory.suggestions import suggest_memory_fact
from app.security.redaction import redact_secrets
from app.runtime import LouiRuntime


class RuntimeThread(QThread):
    """Own a persistent asyncio loop for connectivity polling and chat requests."""

    ready = Signal()
    chunk_received = Signal(object)
    request_failed = Signal(str)
    request_finished = Signal()
    approval_requested = Signal(str, str, object)

    def __init__(self, runtime: LouiRuntime) -> None:
        super().__init__()
        self.runtime = runtime
        self.loop: asyncio.AbstractEventLoop | None = None
        self._approval_ids = itertools.count(1)
        self._pending_approvals: dict[str, asyncio.Future[bool]] = {}
        self.runtime.agent._approval_handler = self.request_approval

    def run(self) -> None:
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        try:
            # Start runtime tasks while this thread's asyncio loop is actually running.
            self.loop.run_until_complete(self._start_runtime())
            self.ready.emit()
            self.loop.run_forever()
        finally:
            self.loop.run_until_complete(self.runtime.stop())
            self.loop.close()
            self.loop = None

    async def _start_runtime(self) -> None:
        """Initialize runtime services from inside the active asyncio loop."""
        self.runtime.start()

    async def request_approval(self, tool_name: str, arguments: dict, call_id: str) -> bool:
        loop = asyncio.get_running_loop()
        request_id = str(next(self._approval_ids))
        future: asyncio.Future[bool] = loop.create_future()
        self._pending_approvals[request_id] = future
        self.approval_requested.emit(request_id, tool_name, dict(arguments))
        try:
            return await asyncio.wait_for(future, timeout=120)
        except asyncio.TimeoutError:
            return False
        finally:
            self._pending_approvals.pop(request_id, None)

    def resolve_approval(self, request_id: str, approved: bool) -> None:
        if self.loop is None or not self.loop.is_running():
            return
        def finish() -> None:
            future = self._pending_approvals.get(request_id)
            if future is not None and not future.done():
                future.set_result(approved)
        self.loop.call_soon_threadsafe(finish)

    def submit(self, request: IntelligenceRequest) -> None:
        if self.loop is None or not self.loop.is_running():
            self.request_failed.emit("LOUI is still starting. Please try again.")
            self.request_finished.emit()
            return
        asyncio.run_coroutine_threadsafe(self._consume(request), self.loop)

    async def _consume(self, request: IntelligenceRequest) -> None:
        try:
            async for chunk in self.runtime.agent.stream_generate(request):
                self.chunk_received.emit(chunk)
        except Exception as exc:
            # Provider errors can contain endpoint details; keep the UI message concise.
            safe_detail = redact_secrets(
                str(exc),
                extra_secrets=[self.runtime.secrets.get_secret("OPENAI_API_KEY") or ""],
            )
            self.request_failed.emit(f"{type(exc).__name__}: {safe_detail}")
        finally:
            self.request_finished.emit()

    def shutdown(self) -> None:
        if self.loop is not None and self.loop.is_running():
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.wait(5000)




class SpeechThread(QThread):
    """Run text-to-speech away from the UI thread."""

    failed = Signal(str)

    def __init__(self, text: str) -> None:
        super().__init__()
        self.text = text
        self._stop_event = threading.Event()

    def stop_speaking(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        try:
            from app.voice.output import speak_text
            speak_text(self.text, stop_event=self._stop_event)
        except Exception as exc:
            self.failed.emit(f"Voice output failed: {type(exc).__name__}. Check audio settings.")


class WakeWordThread(QThread):
    """Run the local microphone wake-word listener outside the UI thread."""

    detected = Signal()
    command_received = Signal(str)
    failed = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._listener = None

    def run(self) -> None:
        try:
            from app.voice.wake_word import WakeWordListener
            self._listener = WakeWordListener()
            self._listener.listen(self.detected.emit, self.command_received.emit)
        except Exception as exc:
            self.failed.emit(str(exc))

    def stop_listening(self) -> None:
        if self._listener is not None:
            self._listener.stop()
        self.requestInterruption()
        self.wait(4000)


class MemoryManagerDialog(QDialog):
    """Review, add, and remove user-approved local memory facts."""

    def __init__(self, memory, parent=None) -> None:
        super().__init__(parent)
        self.memory = memory
        self.setWindowTitle("LOUI Memory Manager")
        self.resize(620, 440)
        layout = QVBoxLayout(self)
        intro = QLabel("These facts are saved on this computer and shared with Online AI and Ollama.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.fact_list = QListWidget()
        layout.addWidget(self.fact_list, 1)
        self.category_input = QLineEdit()
        self.category_input.setPlaceholderText("Category (e.g. preferences, projects)")
        layout.addWidget(self.category_input)
        self.fact_input = QLineEdit()
        self.fact_input.setPlaceholderText("Fact to remember")
        layout.addWidget(self.fact_input)
        actions = QHBoxLayout()
        add_button = QPushButton("Save fact")
        add_button.clicked.connect(self.add_fact)
        actions.addWidget(add_button)
        delete_button = QPushButton("Delete selected")
        delete_button.clicked.connect(self.delete_selected)
        actions.addWidget(delete_button)
        clear_button = QPushButton("Clear all facts")
        clear_button.clicked.connect(self.clear_facts)
        actions.addWidget(clear_button)
        close_button = QPushButton("Close")
        close_button.clicked.connect(self.accept)
        actions.addWidget(close_button)
        layout.addLayout(actions)
        self.refresh()

    def refresh(self) -> None:
        self.fact_list.clear()
        for fact in self.memory.personal_facts():
            item = QListWidgetItem(f"{fact.category.title()}  —  {fact.fact}")
            item.setData(Qt.ItemDataRole.UserRole, fact.id)
            self.fact_list.addItem(item)

    def add_fact(self) -> None:
        category = self.category_input.text().strip()
        fact = self.fact_input.text().strip()
        if not category or not fact:
            QMessageBox.information(self, "Memory", "Enter both a category and a fact.")
            return
        try:
            self.memory.save_fact(category, fact)
        except ValueError as exc:
            QMessageBox.warning(self, "Memory", str(exc))
            return
        self.category_input.clear()
        self.fact_input.clear()
        self.refresh()

    def delete_selected(self) -> None:
        item = self.fact_list.currentItem()
        if item is None:
            return
        self.memory.delete_fact(item.data(Qt.ItemDataRole.UserRole))
        self.refresh()

    def clear_facts(self) -> None:
        if QMessageBox.question(
            self, "Clear saved facts", "Delete every saved personal fact?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        self.memory.clear_personal_facts()
        self.refresh()


class FloatingMascot(QWidget):
    """Small always-on-top animated mascot; clicking it opens the chat."""

    def __init__(self, on_click) -> None:
        super().__init__(
            None,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self._on_click = on_click
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(170, 274)
        self.art = QLabel(self)
        self.art.setGeometry(0, 0, 170, 274)
        self.art.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.art.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        mascot_path = Path(__file__).parent / "assets" / "loui_mascot.png"
        pixmap = QPixmap(str(mascot_path))
        if not pixmap.isNull():
            self.art.setPixmap(
                pixmap.scaled(
                    self.art.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )

        screen = QApplication.primaryScreen()
        bounds = screen.availableGeometry() if screen else None
        start = QPoint(
            bounds.right() - self.width() - 22 if bounds else 40,
            bounds.bottom() - self.height() - 45 if bounds else 80,
        )
        self.move(start)
        self.float_animation = QPropertyAnimation(self, b"pos", self)
        self.float_animation.setDuration(2600)
        self.float_animation.setStartValue(start)
        self.float_animation.setKeyValueAt(0.5, QPoint(start.x(), start.y() - 16))
        self.float_animation.setEndValue(start)
        self.float_animation.setEasingCurve(QEasingCurve.Type.InOutSine)
        self.float_animation.setLoopCount(-1)
        self.float_animation.start()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._on_click()
        super().mousePressEvent(event)


class ChatWindow(QMainWindow):
    """Simple streaming chat window for the LOUI assistant."""

    def __init__(self, runtime: LouiRuntime) -> None:
        super().__init__()
        self.runtime = runtime
        self.messages: list[ChatMessage] = runtime.memory.recent_messages()
        self._assistant_text = ""
        self._last_assistant_text = ""
        self._speech_thread: SpeechThread | None = None
        self._speak_next_reply = False
        self._wake_thread: WakeWordThread | None = None
        self._quit_requested = False

        self.setWindowTitle("LOUI — AI Assistant")
        self.resize(1000, 720)
        self.setMinimumSize(680, 480)

        central = QWidget(self)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)

        header = QHBoxLayout()
        brand = QLabel("LOUI")
        brand.setObjectName("brand")
        subtitle = QLabel("Your personal AI assistant")
        subtitle.setObjectName("subtitle")
        header.addWidget(brand)
        header.addWidget(subtitle)
        header.addStretch()
        self.status_label = QLabel("Starting…")
        self.status_label.setObjectName("status")
        header.addWidget(self.status_label)
        layout.addLayout(header)

        self.chat_view = QTextBrowser()
        self.chat_view.setObjectName("chatView")
        self.chat_view.setOpenExternalLinks(True)
        self.chat_view.setPlaceholderText("Your conversation will appear here.")
        for saved_message in self.messages:
            self._append_line("YOU" if saved_message.role == "user" else "LOUI", saved_message.content)
        layout.addWidget(self.chat_view, 1)

        self.input_box = QTextEdit()
        self.input_box.setObjectName("messageInput")
        self.input_box.setPlaceholderText("Message LOUI… (Enter to send, Shift+Enter for a new line)")
        self.input_box.setFixedHeight(92)
        layout.addWidget(self.input_box)

        footer = QHBoxLayout()
        self.hint_label = QLabel("Online AI preferred · Local Ollama fallback")
        self.hint_label.setObjectName("subtitle")
        footer.addWidget(self.hint_label)
        footer.addStretch()
        self.provider_selector = QComboBox()
        self.provider_selector.addItem("Automatic", "auto")
        self.provider_selector.addItem("Online AI", "online")
        self.provider_selector.addItem("Ollama (offline)", "offline")
        self.provider_selector.setToolTip("Choose which AI provider handles new messages.")
        footer.addWidget(self.provider_selector)
        self.wake_button = QPushButton("Enable “LOUI” wake word")
        self.wake_button.setCheckable(True)
        self.wake_button.setToolTip("When enabled, LOUI continuously listens locally for its wake word. Audio is not saved or uploaded.")
        self.wake_button.toggled.connect(self.toggle_wake_word)
        footer.addWidget(self.wake_button)
        self.speak_button = QPushButton("Speak reply")
        self.speak_button.setEnabled(False)
        self.speak_button.clicked.connect(self.toggle_speech)
        footer.addWidget(self.speak_button)
        self.memory_manager_button = QPushButton("Manage memories")
        self.memory_manager_button.clicked.connect(self.open_memory_manager)
        footer.addWidget(self.memory_manager_button)
        self.clear_memory_button = QPushButton("Clear memory")
        self.clear_memory_button.clicked.connect(self.clear_memory)
        footer.addWidget(self.clear_memory_button)
        self.send_button = QPushButton("Send")
        self.send_button.setObjectName("sendButton")
        self.send_button.setDefault(True)
        self.send_button.clicked.connect(self.send_message)
        footer.addWidget(self.send_button)
        layout.addLayout(footer)
        self.setCentralWidget(central)

        self.setStyleSheet("""
            QMainWindow, QWidget { background: #060A14; color: #EAF4FF; }
            QLabel#brand { color: #00D4FF; font-size: 25px; font-weight: 700; }
            QLabel#subtitle { color: #8294AD; font-size: 12px; }
            QLabel#status { color: #00D4FF; padding: 6px 10px; border: 1px solid #17334B; border-radius: 10px; }
            QTextBrowser#chatView, QTextEdit#messageInput {
                background: #0B1324; border: 1px solid #1A2B43;
                border-radius: 12px; padding: 12px; color: #EAF4FF;
                selection-background-color: #0077FF;
            }
            QPushButton#sendButton {
                background: #0077FF; color: white; border: 0;
                border-radius: 9px; padding: 10px 25px; font-weight: 600;
            }
            QPushButton#sendButton:hover { background: #0095FF; }
            QPushButton#sendButton:disabled { background: #26364B; color: #8294AD; }
        """)

        self.worker = RuntimeThread(runtime)
        self.worker.ready.connect(self._on_ready)
        self.worker.chunk_received.connect(self._on_chunk)
        self.worker.request_failed.connect(self._on_error)
        self.worker.request_finished.connect(self._on_finished)
        self.worker.approval_requested.connect(self._on_approval_requested)
        self.worker.start()
        self.input_box.installEventFilter(self)

        self.mascot = FloatingMascot(self.showNormal)
        self.mascot.show()
        self._tray_available = QSystemTrayIcon.isSystemTrayAvailable()
        self.tray_icon = QSystemTrayIcon(
            QApplication.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon), self
        )
        self.tray_icon.setToolTip("LOUI — running in the background")
        tray_menu = QMenu()
        show_action = tray_menu.addAction("Open LOUI chat")
        show_action.triggered.connect(self.showNormal)
        self.mascot_action = tray_menu.addAction("Hide floating mascot")
        self.mascot_action.triggered.connect(self._toggle_mascot)
        self.startup_action = tray_menu.addAction("Launch at Windows sign-in")
        self.startup_action.setCheckable(True)
        self.startup_action.setChecked(self._startup_enabled())
        self.startup_action.toggled.connect(self._set_startup)
        tray_menu.addSeparator()
        quit_action = tray_menu.addAction("Quit LOUI")
        quit_action.triggered.connect(self.quit_app)
        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.activated.connect(self._tray_activated)
        if self._tray_available:
            self.tray_icon.show()

    def _on_ready(self) -> None:
        self.status_label.setText("Ready")
        self.input_box.setFocus()

    def eventFilter(self, watched: object, event: object) -> bool:
        from PySide6.QtCore import QEvent, Qt

        if watched is self.input_box and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                    return False
                self.send_message()
                return True
        return super().eventFilter(watched, event)

    def _append_line(self, label: str, content: str) -> None:
        self.chat_view.moveCursor(QTextCursor.MoveOperation.End)
        self.chat_view.insertPlainText(f"\n{label}\n{content}\n")
        self.chat_view.moveCursor(QTextCursor.MoveOperation.End)

    def send_message(self) -> None:
        text = self.input_box.toPlainText().strip()
        if not text or not self.worker.isRunning() or self.send_button.isEnabled() is False:
            return

        self.input_box.clear()
        user_message = ChatMessage(role="user", content=text)
        self.messages.append(user_message)
        memory_suggestion = suggest_memory_fact(text)
        if memory_suggestion:
            category, fact = memory_suggestion
            answer = QMessageBox.question(
                self,
                "Save a LOUI memory?",
                f"LOUI noticed something you explicitly asked it to remember:\\n\\n{fact}\\n\\nSave this on this computer?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer == QMessageBox.StandardButton.Yes:
                self.runtime.memory.save_fact(category, fact)
        self.runtime.memory.add_message(user_message)
        self._append_line("YOU", text)
        self._append_line("LOUI", "")
        self._assistant_text = ""
        request_messages = list(self.messages)
        request_messages.insert(0, ChatMessage(role="system", content=LOUI_PERSONALITY))
        saved_context = self.runtime.memory.personal_context()
        if saved_context:
            request_messages.insert(1, ChatMessage(role="system", content=saved_context))
        request = IntelligenceRequest(
            messages=tuple(request_messages),
            tier="balanced",
            stream=True,
            provider_override=self.provider_selector.currentData(),
        )
        self.send_button.setEnabled(False)
        self.status_label.setText("Thinking…")
        self.worker.submit(request)

    def _on_chunk(self, chunk: IntelligenceChunk) -> None:
        if chunk.capability_notices:
            for notice in chunk.capability_notices:
                self._append_line("NOTICE", notice)
        if chunk.delta_text:
            self._assistant_text += chunk.delta_text
            self.chat_view.moveCursor(QTextCursor.MoveOperation.End)
            self.chat_view.insertPlainText(chunk.delta_text)
            self.chat_view.moveCursor(QTextCursor.MoveOperation.End)
        if chunk.tool_calls:
            names = ", ".join(call.name for call in chunk.tool_calls)
            self._append_line("TOOL REQUEST", f"{names} (LOUI is checking permissions)")

    def _on_approval_requested(self, request_id: str, tool_name: str, arguments: object) -> None:
        details = "\n".join(f"{key}: {value}" for key, value in dict(arguments).items())
        answer = QMessageBox.question(
            self,
            "LOUI permission request",
            f"LOUI wants to run: {tool_name}\n\n{details}\n\nAllow this one action?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        self.worker.resolve_approval(request_id, answer == QMessageBox.StandardButton.Yes)

    def _on_error(self, message: str) -> None:
        self._append_line("ERROR", message)
        self.status_label.setText("Response failed")

    def _on_finished(self) -> None:
        if self._assistant_text:
            assistant_message = ChatMessage(role="assistant", content=self._assistant_text)
            self.messages.append(assistant_message)
            self.runtime.memory.add_message(assistant_message)
            self._last_assistant_text = self._assistant_text.strip()
            self.speak_button.setEnabled(bool(self._last_assistant_text))
            self.chat_view.moveCursor(QTextCursor.MoveOperation.End)
            self.chat_view.insertPlainText("\n\n")
        self.send_button.setEnabled(True)
        if self._speak_next_reply and self._last_assistant_text:
            self._speak_next_reply = False
            self.speak_last_reply()
        else:
            self._speak_next_reply = False
        if self.status_label.text() != "Response failed":
            self.status_label.setText("Ready")
        self.input_box.setFocus()

    def toggle_wake_word(self, enabled: bool) -> None:
        if enabled:
            self._wake_thread = WakeWordThread()
            self._wake_thread.detected.connect(self._on_wake_word_detected)
            self._wake_thread.command_received.connect(self._on_voice_command)
            self._wake_thread.failed.connect(self._on_wake_word_failed)
            self._wake_thread.finished.connect(self._on_wake_word_finished)
            self.wake_button.setText("Listening for LOUI…")
            self.status_label.setText("Wake word listening")
            self._wake_thread.start()
            return
        if self._wake_thread is not None and self._wake_thread.isRunning():
            self._wake_thread.stop_listening()
        self.wake_button.setText("Enable “LOUI” wake word")
        if self.status_label.text() == "Wake word listening":
            self.status_label.setText("Ready")

    def _on_wake_word_detected(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.status_label.setText("Listening for your command…")
        self._append_line("VOICE", "I heard you. Listening for your command…")

    def _on_voice_command(self, transcript: str) -> None:
        """Send the locally transcribed utterance through the normal chat pipeline."""
        if not self.wake_button.isChecked() or not transcript.strip():
            return
        self.input_box.setPlainText(transcript.strip())
        self._speak_next_reply = True
        self.status_label.setText("Command recognized")
        self.send_message()

    def _on_wake_word_failed(self, message: str) -> None:
        self.wake_button.blockSignals(True)
        self.wake_button.setChecked(False)
        self.wake_button.blockSignals(False)
        self.wake_button.setText("Enable “LOUI” wake word")
        self.status_label.setText("Wake word unavailable")
        QMessageBox.warning(
            self,
            "LOUI wake word",
            f"Could not start local wake-word listening.\\n\\n{message}",
        )

    def _on_wake_word_finished(self) -> None:
        if not self.wake_button.isChecked():
            self.wake_button.setText("Enable “LOUI” wake word")
            if self.status_label.text() == "Wake word listening":
                self.status_label.setText("Ready")

    def speak_last_reply(self) -> None:
        """Speak the latest reply only after the user presses the button."""
        if not self._last_assistant_text:
            return
        if self._speech_thread is not None and self._speech_thread.isRunning():
            return
        self.speak_button.setEnabled(True)
        self.speak_button.setText("Stop speaking")
        self._speech_thread = SpeechThread(self._last_assistant_text)
        self._speech_thread.failed.connect(self._on_speech_failed)
        self._speech_thread.finished.connect(self._on_speech_finished)
        self._speech_thread.start()

    def toggle_speech(self) -> None:
        if self._speech_thread is not None and self._speech_thread.isRunning():
            self._speech_thread.stop_speaking()
            self.speak_button.setText("Stopping…")
            self.speak_button.setEnabled(False)
            return
        self.speak_last_reply()

    def _on_speech_failed(self, message: str) -> None:
        self.status_label.setText(message)
        self._append_line("VOICE", message)

    def _on_speech_finished(self) -> None:
        self.speak_button.setText("Speak reply")
        self.speak_button.setEnabled(bool(self._last_assistant_text))

    def open_memory_manager(self) -> None:
        dialog = MemoryManagerDialog(self.runtime.memory, self)
        dialog.exec()

    def clear_memory(self) -> None:
        answer = QMessageBox.question(
            self,
            "Clear LOUI memory",
            "Delete LOUI's locally saved conversation history on this computer?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.runtime.memory.clear()
        self.messages.clear()
        self.chat_view.clear()
        self._assistant_text = ""
        self._last_assistant_text = ""
        self.speak_button.setEnabled(False)

    @staticmethod
    def _startup_file() -> Path | None:
        if os.name != "nt" or not os.environ.get("APPDATA"):
            return None
        return (
            Path(os.environ["APPDATA"])
            / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            / "Startup" / "LOUI Background.bat"
        )

    def _startup_enabled(self) -> bool:
        startup = self._startup_file()
        return bool(startup and startup.exists())

    def _set_startup(self, enabled: bool) -> None:
        startup = self._startup_file()
        if startup is None:
            self.startup_action.setChecked(False)
            return
        try:
            if enabled:
                startup.parent.mkdir(parents=True, exist_ok=True)
                pythonw = Path(sys.executable).with_name("pythonw.exe")
                interpreter = pythonw if pythonw.exists() else Path(sys.executable)
                app_dir = Path(__file__).resolve().parents[2]
                startup.write_text(
                    "@echo off\r\n"
                    f'cd /d "{app_dir}"\r\n'
                    f'start "" "{interpreter}" -m app.main\r\n',
                    encoding="utf-8",
                )
            elif startup.exists():
                startup.unlink()
        except OSError as exc:
            QMessageBox.warning(
                self, "LOUI startup setting",
                f"Could not update the Windows sign-in setting: {exc}",
            )
            self.startup_action.blockSignals(True)
            self.startup_action.setChecked(self._startup_enabled())
            self.startup_action.blockSignals(False)

    def _toggle_mascot(self) -> None:
        if self.mascot.isVisible():
            self.mascot.hide()
            self.mascot_action.setText("Show floating mascot")
        else:
            self.mascot.show()
            self.mascot_action.setText("Hide floating mascot")

    def _tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.showNormal()
            self.raise_()
            self.activateWindow()

    def quit_app(self) -> None:
        self._quit_requested = True
        self.mascot.hide()
        self.tray_icon.hide()
        if self._wake_thread is not None and self._wake_thread.isRunning():
            self._wake_thread.stop_listening()
        if self._speech_thread is not None and self._speech_thread.isRunning():
            self._speech_thread.stop_speaking()
            self._speech_thread.wait(3000)
        self.worker.shutdown()
        QApplication.quit()

    def closeEvent(self, event: object) -> None:
        if self._tray_available and not self._quit_requested:
            event.ignore()
            self.hide()
            self.tray_icon.showMessage(
                "LOUI is still running",
                "Use the LOUI tray icon or floating mascot to reopen the assistant.",
                QSystemTrayIcon.MessageIcon.Information,
                2500,
            )
            return
        self._quit_requested = True
        self.mascot.hide()
        self.tray_icon.hide()
        if self._wake_thread is not None and self._wake_thread.isRunning():
            self._wake_thread.stop_listening()
        if self._speech_thread is not None and self._speech_thread.isRunning():
            self._speech_thread.stop_speaking()
            self._speech_thread.wait(3000)
        self.worker.shutdown()
        super().closeEvent(event)
        QApplication.quit()


def run_desktop(runtime: LouiRuntime) -> int:
    """Launch the LOUI desktop application."""
    app = QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False)
    window = ChatWindow(runtime)
    window.show()
    return app.exec()
