from app.intelligence.types import ChatMessage
from app.memory.store import ConversationMemory


def test_memory_persists_recent_conversation_and_reopens(tmp_path):
    database = tmp_path / "memory" / "loui.db"
    memory = ConversationMemory(database, max_messages=4)
    memory.add_message(ChatMessage(role="user", content="Hello"))
    memory.add_message(ChatMessage(role="assistant", content="Hi there"))

    reopened = ConversationMemory(database, max_messages=4)
    assert reopened.recent_messages() == [
        ChatMessage(role="user", content="Hello"),
        ChatMessage(role="assistant", content="Hi there"),
    ]


def test_memory_limits_history_and_can_be_cleared(tmp_path):
    memory = ConversationMemory(tmp_path / "loui.db", max_messages=2)
    memory.add_message(ChatMessage(role="user", content="One"))
    memory.add_message(ChatMessage(role="assistant", content="Two"))
    memory.add_message(ChatMessage(role="user", content="Three"))

    assert [message.content for message in memory.recent_messages()] == ["Two", "Three"]
    memory.clear()
    assert memory.recent_messages() == []


def test_memory_ignores_tool_and_empty_messages(tmp_path):
    memory = ConversationMemory(tmp_path / "loui.db")
    memory.add_message(ChatMessage(role="tool", content="tool output"))
    memory.add_message(ChatMessage(role="user", content="  "))
    assert memory.recent_messages() == []
