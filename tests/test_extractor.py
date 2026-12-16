import pymupdf
import pytest
from app.services.extractor import extract_pdf


@pytest.mark.asyncio
async def test_extract_pdf_reads_text(tmp_path):
    pdf_file = tmp_path / "sample.pdf"
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Transformer architectures replace recurrence with self-attention.")
    doc.save(str(pdf_file))
    doc.close()

    extracted = await extract_pdf(str(pdf_file))
    assert "self-attention" in extracted
