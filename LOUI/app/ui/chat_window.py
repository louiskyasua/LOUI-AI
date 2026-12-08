"""PySide6 desktop chat interface connected to the LOUI runtime."""

from __future__ import annotations

import asyncio
import itertools
from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QMessageBox,
    QTextBrowser,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.intelligence.types import ChatMessage, IntelligenceChunk, IntelligenceRequest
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
        self.runtime.start()
        self.ready.emit()
        try:
            self.loop.run_forever()
        finally:
            self.loop.run_until_complete(self.runtime.stop())
            self.loop.close()
            self.loop = None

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
            self.request_failed.emit(
                f"{type(exc).__name__}. Check your OpenAI configuration or Ollama service."
            )
        finally:
            self.request_finished.emit()

    def shutdown(self) -> None:
        if self.loop is not None and self.loop.is_running():
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.wait(5000)


class ChatWindow(QMainWindow):
    """Simple streaming chat window for the LOUI assistant."""

    def __init__(self, runtime: LouiRuntime) -> None:
        super().__init__()
        self.runtime = runtime
        self.messages: list[ChatMessage] = []
        self._assistant_text = ""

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
        self.messages.append(ChatMessage(role="user", content=text))
        self._append_line("YOU", text)
        self._append_line("LOUI", "")
        self._assistant_text = ""
        request = IntelligenceRequest(
            messages=tuple(self.messages),
            tier="balanced",
            stream=True,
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
            self.messages.append(ChatMessage(role="assistant", content=self._assistant_text))
            self.chat_view.moveCursor(QTextCursor.MoveOperation.End)
            self.chat_view.insertPlainText("\n\n")
        self.send_button.setEnabled(True)
        if self.status_label.text() != "Response failed":
            self.status_label.setText("Ready")
        self.input_box.setFocus()

    def closeEvent(self, event: object) -> None:
        self.worker.shutdown()
        super().closeEvent(event)


def run_desktop(runtime: LouiRuntime) -> int:
    """Launch the LOUI desktop application."""
    app = QApplication.instance() or QApplication([])
    window = ChatWindow(runtime)
    window.show()
    return app.exec()
