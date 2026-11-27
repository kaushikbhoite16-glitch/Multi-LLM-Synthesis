"""
Session Conversation Context Window utilities.
Preserves recent multi-turn user choices and entity context across queries
(e.g., remembering "Apple company" across turns when the user later asks "what is apple?").
"""

from typing import Dict, List, Optional

from app.schemas.pydantic_models import ConversationTurn


CONTEXT_SYSTEM_INSTRUCTION = (
    "You are answering within an ongoing multi-turn conversation. "
    "Use the prior conversation turns to remember the user's stated choices, "
    "preferences, and specific entities (for example, if earlier turns discussed "
    "Apple Inc. / Apple company, interpret follow-up mentions of 'apple' as "
    "Apple Inc., not the fruit)."
)


def trim_context_window(
    history: Optional[List[ConversationTurn]],
    max_turns: int = 8,
    max_chars_per_turn: int = 500,
    max_total_chars: int = 2600,
) -> List[Dict[str, str]]:
    """Keeps the most recent conversation turns bounded within a safe token budget."""
    if not history:
        return []

    recent = history[-max_turns:]
    trimmed: List[Dict[str, str]] = []
    total_chars = 0

    for turn in reversed(recent):
        text = turn.content.strip()
        if not text:
            continue
        if len(text) > max_chars_per_turn:
            text = text[:max_chars_per_turn].rsplit(" ", 1)[0] + "..."
        if total_chars + len(text) > max_total_chars and trimmed:
            break
        trimmed.append({"role": turn.role, "content": text})
        total_chars += len(text)

    trimmed.reverse()
    return trimmed


def build_retrieval_query(
    current_query: str,
    history: List[Dict[str, str]],
) -> str:
    """
    Enriches RAG retrieval with anchor + recent conversation context so ambiguous
    follow-up queries (e.g., 'what is apple?' 3-4 turns later) retrieve chunks
    matching prior entity choices (e.g., Apple Inc.).
    """
    if not history:
        return current_query

    user_msgs = [t["content"] for t in history if t["role"] == "user"]
    asst_msgs = [t["content"] for t in history if t["role"] == "assistant"]

    hints: List[str] = []
    if user_msgs:
        hints.append(user_msgs[0][:100])
        if len(user_msgs) > 1:
            hints.append(user_msgs[-1][:80])
    if asst_msgs:
        hints.append(asst_msgs[-1][:120])

    if not hints:
        return current_query

    context_hint = " | ".join(hints)
    return f"{current_query.strip()} (Context: {context_hint})"


def build_candidate_messages(
    current_query: str,
    history: List[Dict[str, str]],
) -> List[Dict[str, str]]:
    """Constructs multi-turn chat messages for candidate LLM execution."""
    if not history:
        return [{"role": "user", "content": current_query}]

    messages: List[Dict[str, str]] = [{"role": "system", "content": CONTEXT_SYSTEM_INSTRUCTION}]
    messages.extend(history)
    messages.append({"role": "user", "content": current_query})
    return messages


def format_history_summary(history: List[Dict[str, str]]) -> str:
    """Formats conversation history into a concise readable block for synthesis context."""
    if not history:
        return ""
    lines = ["### Conversation Context Window (Prior User Choices & Turns)"]
    for turn in history:
        label = "User" if turn["role"] == "user" else "Assistant"
        lines.append(f"- **{label}:** {turn['content']}")
    return "\n".join(lines)
