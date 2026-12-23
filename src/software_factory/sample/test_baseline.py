import unittest

from server.results import list_results
from web.results import render_results


class ListTests(unittest.TestCase):
    def test_second_page(self):
        self.assertEqual(list_results("north", "open", 2), (list(range(21, 41)), 300))
        page = render_results("north", "open", 2)
        self.assertIn("Showing 20 of 300", page)
        self.assertEqual(page.count("<li>"), 20)

    def test_filter_and_account(self):
        self.assertEqual(list_results("south", "open", 1), (list(range(301, 306)), 5))
        self.assertEqual(list_results("north", "closed", 1), ([306], 1))

    def test_sort_before_pagination(self):
        ids, _ = list_results("north", "open", 2, descending=True)
        self.assertEqual(ids, list(range(280, 260, -1)))


if __name__ == "__main__":
    unittest.main()
