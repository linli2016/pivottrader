import unittest
from fastapi import HTTPException
from application.router import list_books, get_book


class TestBooksApi(unittest.TestCase):
    def test_list_books_returns_study_guides(self):
        result = list_books()
        self.assertIn("books", result)
        slugs = [b["slug"] for b in result["books"]]
        self.assertIn("trading_in_the_zone", slugs)
        self.assertIn("maximum_trading_gains_with_anchored_vwap", slugs)
        self.assertIn("technical_analysis_using_multiple_timeframes", slugs)

        titz = next(b for b in result["books"] if b["slug"] == "trading_in_the_zone")
        self.assertEqual(titz["title"], "Trading in the Zone")
        self.assertEqual(titz["author"], "Mark Douglas")
        self.assertTrue(len(titz["thesis"]) > 20)

    def test_get_book_returns_content(self):
        book = get_book("trading_in_the_zone")
        self.assertEqual(book["slug"], "trading_in_the_zone")
        self.assertEqual(book["title"], "Trading in the Zone")
        self.assertIn("Core Mantras", book["content"])

    def test_get_book_rejects_invalid_slug(self):
        with self.assertRaises(HTTPException) as ctx:
            get_book("../rules")
        self.assertEqual(ctx.exception.status_code, 400)

    def test_get_book_not_found(self):
        with self.assertRaises(HTTPException) as ctx:
            get_book("nonexistent_book_xyz")
        self.assertEqual(ctx.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
