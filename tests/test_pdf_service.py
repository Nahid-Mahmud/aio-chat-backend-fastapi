import unittest

from app.services.pdf_service import HighlightRect, PdfLine, _chunk_page_lines


class TestChunkPageLinesHighlights(unittest.TestCase):
    def test_overlap_line_is_kept_in_text_but_excluded_from_highlights(self) -> None:
        line_a = PdfLine("a" * 400, HighlightRect(1, 0.1, 0.1, 0.8, 0.05))
        line_b = PdfLine("b" * 290, HighlightRect(1, 0.1, 0.2, 0.8, 0.05))
        line_c = PdfLine("c" * 100, HighlightRect(1, 0.1, 0.3, 0.8, 0.05))

        chunks = _chunk_page_lines([line_a, line_b, line_c], page_number=1, start_index=0)

        self.assertEqual(len(chunks), 2)
        self.assertEqual(chunks[0].text, f"{line_a.text} {line_b.text}")
        self.assertEqual(
            chunks[0].highlights,
            [line_a.rect.to_dict(), line_b.rect.to_dict()],
        )
        # Overlap line_b remains in chunk text for retrieval context...
        self.assertEqual(chunks[1].text, f"{line_b.text} {line_c.text}")
        # ...but is excluded from chunk highlights so only line_c is marked.
        self.assertEqual(chunks[1].highlights, [line_c.rect.to_dict()])

    def test_single_chunk_highlights_all_its_lines(self) -> None:
        line_a = PdfLine("hello", HighlightRect(1, 0.1, 0.1, 0.5, 0.05))
        line_b = PdfLine("world", HighlightRect(1, 0.1, 0.2, 0.5, 0.05))

        (chunk,) = _chunk_page_lines([line_a, line_b], page_number=1, start_index=0)

        self.assertEqual(
            chunk.highlights,
            [line_a.rect.to_dict(), line_b.rect.to_dict()],
        )


if __name__ == "__main__":
    unittest.main()
