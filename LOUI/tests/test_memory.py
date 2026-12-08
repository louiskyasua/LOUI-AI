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


def test_personal_facts_persist_and_are_shared_as_context(tmp_path):
    database = tmp_path / "loui.db"
    memory = ConversationMemory(database)
    fact_id = memory.save_fact("Preferences", "Prefers short, one-step technical instructions.")

    reopened = ConversationMemory(database)
    facts = reopened.personal_facts()
    assert len(facts) == 1
    assert facts[0].id == fact_id
    assert facts[0].category == "preferences"
    assert "Prefers short, one-step technical instructions." in reopened.personal_context()


def test_personal_facts_deduplicate_and_can_be_deleted(tmp_path):
    memory = ConversationMemory(tmp_path / "loui.db")
    first = memory.save_fact("project", "Building LOUI")
    second = memory.save_fact("PROJECT", "Building LOUI")
    assert first == second
    assert memory.delete_fact(first) is True
    assert memory.delete_fact(first) is False
    assert memory.personal_facts() == []


def test_personal_facts_validate_input_and_clear_separately(tmp_path):
    memory = ConversationMemory(tmp_path / "loui.db")
    memory.add_message(ChatMessage(role="user", content="Keep this chat"))
    try:
        memory.save_fact("", "missing category")
    except ValueError:
        pass
    else:
        raise AssertionError("Empty categories must be rejected")
    memory.save_fact("project", "Building LOUI")
    memory.clear_personal_facts()
    assert memory.personal_facts() == []
    assert [m.content for m in memory.recent_messages()] == ["Keep this chat"]
