from unittest.mock import AsyncMock
import pytest
from app.services.summarizer import SummarizerService


@pytest.mark.asyncio
async def test_summarize_triggers_map_reduce_on_large_text():
    service = SummarizerService()
    service._call_llm = AsyncMock(
        side_effect=["Part 1 notes", "Part 2 notes", "<b>📌 TL;DR</b>\nFinal brief"]
    )

    long_text = "A" * 150
    result = await service.summarize(long_text, chunk_size=100)

    assert service._call_llm.call_count == 3
    assert "<b>📌 TL;DR</b>" in result
