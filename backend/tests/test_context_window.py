from app.schemas.pydantic_models import ConversationTurn, RankedResponse
from app.services.context_window import (
    build_candidate_messages,
    build_retrieval_query,
    format_history_summary,
    trim_context_window,
)
from app.services.rank_guided_client import _format_chat_messages, build_rank_guided_payload


def test_apple_company_context_window_disambiguation():
    history = [
        ConversationTurn(role="user", content="Tell me about Apple company and its iPhone hardware ecosystem."),
        ConversationTurn(role="assistant", content="Apple Inc. is a technology company known for iPhone, Mac, and iOS."),
        ConversationTurn(role="user", content="Who is its CEO?"),
        ConversationTurn(role="assistant", content="Tim Cook is the CEO of Apple Inc."),
        ConversationTurn(role="user", content="What are its main services?"),
        ConversationTurn(role="assistant", content="Apple Inc. offers iCloud, Apple Music, and the App Store."),
    ]

    trimmed = trim_context_window(history, max_turns=8)
    assert len(trimmed) == 6

    # RAG retrieval query must carry prior Apple Inc. context
    rag_q = build_retrieval_query("what is apple?", trimmed)
    assert "what is apple?" in rag_q
    assert "Apple" in rag_q

    # Candidate LLM messages must include system disambiguation + prior turns + current query
    msgs = build_candidate_messages("what is apple?", trimmed)
    assert msgs[0]["role"] == "system"
    assert "Apple Inc." in msgs[0]["content"]
    assert msgs[-1] == {"role": "user", "content": "what is apple?"}
    assert len(msgs) == 8

    # Rank-Guided synthesis payload must include Prior Conversation Context
    ranked = [
        RankedResponse(
            rank=1,
            response_id=1,
            model="m1",
            provider="openrouter",
            response_text="Apple Inc. is a multinational technology company.",
            overall_score=9.1,
            quality_score=9.1,
            cost=0.0,
            tokens=10,
            latency_ms=50,
            criteria_scores={"relevance": 9.5},
            reasoning="Clear",
        )
    ]
    payload = build_rank_guided_payload("what is apple?", ranked, conversation_history=trimmed)
    assert len(payload["conversation_history"]) == 6
    chat_msgs = _format_chat_messages(payload)
    assert "### Prior Conversation Context" in chat_msgs[1]["content"]
    assert "Apple Inc." in chat_msgs[1]["content"]
    assert "### Conversation Context Window" in format_history_summary(trimmed)
