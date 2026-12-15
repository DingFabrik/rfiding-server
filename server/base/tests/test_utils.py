from django.http import QueryDict
from django.test import SimpleTestCase

from base.utils import get_int, get_int_list, parse_id


class GetIntListTests(SimpleTestCase):
    def test_parses_integers(self):
        self.assertEqual(get_int_list(QueryDict("ids=1&ids=22"), "ids"), [1, 22])

    def test_drops_malformed_values(self):
        self.assertEqual(
            get_int_list(QueryDict("ids=&ids=abc&ids=-1&ids=1.5&ids=3"), "ids"), [3]
        )

    def test_missing_key(self):
        self.assertEqual(get_int_list(QueryDict(""), "ids"), [])

    def test_drops_non_ascii_digits_and_overflowing_ids(self):
        # "²" passes str.isdigit() but not int(); 19+ digits overflow a 64-bit ID.
        query = QueryDict("ids=²&ids=١&ids=⑤&ids=" + "9" * 19 + "&ids=" + "9" * 18)
        self.assertEqual(get_int_list(query, "ids"), [10**18 - 1])


class ParseIdTests(SimpleTestCase):
    def test_accepts_only_short_ascii_digit_strings(self):
        self.assertEqual(parse_id("0"), 0)
        self.assertEqual(parse_id("42"), 42)
        for value in (None, 5, "", " 1", "1 ", "+1", "-1", "1e3", "0x1", "²", "١", "9" * 19):
            self.assertIsNone(parse_id(value), value)

    def test_get_int(self):
        self.assertEqual(get_int(QueryDict("a=7"), "a"), 7)
        self.assertIsNone(get_int(QueryDict("a=x"), "a"))
        self.assertIsNone(get_int(QueryDict(""), "a"))
        # The last of repeated values, as QueryDict.get() returns.
        self.assertEqual(get_int(QueryDict("a=1&a=2"), "a"), 2)
