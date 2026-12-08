import datetime as dt
import io
import unittest
from decimal import Decimal
from unittest.mock import mock_open, patch

from tally import parsers
from tally.errors import ParseError
from tally.models import Transaction

CHASE_HEADER = "Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #\n"


class ParseAmountTests(unittest.TestCase):
    def test_plain_amount_parses_to_exact_decimal(self):
        self.assertEqual(parsers.parse_amount("12.30"), Decimal("12.30"))

    def test_result_keeps_two_decimal_places(self):
        self.assertEqual(str(parsers.parse_amount("7")), "7.00")

    def test_float_unfriendly_values_are_exact(self):
        total = parsers.parse_amount("0.10") + parsers.parse_amount("0.20")
        self.assertEqual(total, Decimal("0.30"))

    def test_dollar_sign_and_thousands_separator(self):
        self.assertEqual(parsers.parse_amount("$1,234.56"), Decimal("1234.56"))

    def test_negative_sign(self):
        self.assertEqual(parsers.parse_amount("-$5.00"), Decimal("-5.00"))

    def test_parentheses_mean_negative(self):
        self.assertEqual(parsers.parse_amount("(42.10)"), Decimal("-42.10"))

    def test_surrounding_whitespace_ignored(self):
        self.assertEqual(parsers.parse_amount("  3.50 "), Decimal("3.50"))

    def test_blank_amount_raises(self):
        for value in ("", "   ", None):
            with self.subTest(value=value), self.assertRaisesRegex(ParseError, "blank"):
                parsers.parse_amount(value)

    def test_non_numeric_amount_raises(self):
        with self.assertRaisesRegex(ParseError, "invalid amount 'abc'"):
            parsers.parse_amount("abc")

    def test_nan_and_infinity_rejected(self):
        for value in ("NaN", "Infinity"):
            with self.subTest(value=value), self.assertRaises(ParseError):
                parsers.parse_amount(value)

    def test_fraction_of_a_cent_rejected(self):
        with self.assertRaisesRegex(ParseError, "fractions of a cent"):
            parsers.parse_amount("1.005")


class ParseDateTests(unittest.TestCase):
    def test_supported_formats(self):
        expected = dt.date(2026, 11, 3)
        for text in ("2026-11-03", "11/03/2026", "11/03/26", "2026/11/03", "03 Nov 2026",
                     "Nov 03, 2026"):
            with self.subTest(text=text):
                self.assertEqual(parsers.parse_date(text), expected)

    def test_blank_date_raises(self):
        with self.assertRaisesRegex(ParseError, "date is blank"):
            parsers.parse_date(" ")

    def test_unrecognized_date_raises(self):
        with self.assertRaisesRegex(ParseError, "unrecognized date"):
            parsers.parse_date("yesterday")

    def test_impossible_date_raises(self):
        with self.assertRaises(ParseError):
            parsers.parse_date("02/30/2026")


class LayoutTests(unittest.TestCase):
    def test_bank_lookup_is_case_insensitive(self):
        self.assertIs(parsers.get_layout(" Chase "), parsers.BANK_LAYOUTS["chase"])

    def test_unknown_bank_lists_supported_banks(self):
        with self.assertRaisesRegex(ParseError, "supported banks: capitalone, chase"):
            parsers.get_layout("mybank")

    def test_required_columns_for_signed_amount_layout(self):
        layout = parsers.BANK_LAYOUTS["chase"]
        self.assertEqual(layout.required_columns, ("Posting Date", "Description", "Amount"))

    def test_required_columns_for_debit_credit_layout(self):
        layout = parsers.BANK_LAYOUTS["capitalone"]
        self.assertEqual(
            layout.required_columns, ("Transaction Date", "Description", "Debit", "Credit")
        )


class ParseCsvTests(unittest.TestCase):
    def test_chase_layout_maps_fields(self):
        stream = io.StringIO(
            CHASE_HEADER + "DEBIT,11/02/2026,STARBUCKS  STORE 1234,-5.75,DEBIT_CARD,100.00,\n"
        )

        result = parsers.parse_csv(stream, "chase")

        self.assertEqual(
            result,
            [Transaction(dt.date(2026, 11, 2), "STARBUCKS STORE 1234", Decimal("-5.75"))],
        )

    def test_chase_credit_stays_positive(self):
        stream = io.StringIO(CHASE_HEADER + "CREDIT,11/05/2026,PAYROLL,2500.00,ACH,,\n")
        [txn] = parsers.parse_csv(stream, "chase")
        self.assertEqual(txn.amount, Decimal("2500.00"))

    def test_capitalone_debit_becomes_negative_and_credit_positive(self):
        stream = io.StringIO(
            "Transaction Date,Posted Date,Card No.,Description,Category,Debit,Credit\n"
            "2026-11-04,2026-11-05,1234,NETFLIX.COM,Entertainment,15.49,\n"
            "2026-11-18,2026-11-18,1234,AUTOPAY,Payment/Credit,,250.00\n"
        )

        debit, credit = parsers.parse_csv(stream, "capitalone")

        self.assertEqual(debit.amount, Decimal("-15.49"))
        self.assertEqual(credit.amount, Decimal("250.00"))

    def test_discover_purchases_positive_in_file_become_negative(self):
        stream = io.StringIO(
            "Trans. Date,Post Date,Description,Amount,Category\n"
            "11/07/2026,11/08/2026,AMAZON MKTPLACE,23.99,Merchandise\n"
            "11/09/2026,11/09/2026,INTERNET PAYMENT,-100.00,Payments\n"
        )

        purchase, payment = parsers.parse_csv(stream, "discover")

        self.assertEqual(purchase.amount, Decimal("-23.99"))
        self.assertEqual(payment.amount, Decimal("100.00"))

    def test_generic_layout(self):
        stream = io.StringIO("Date,Description,Amount\n2026-11-01,RENT,-1200.00\n")
        [txn] = parsers.parse_csv(stream, "generic")
        self.assertEqual(txn, Transaction(dt.date(2026, 11, 1), "RENT", Decimal("-1200.00")))

    def test_header_whitespace_is_ignored(self):
        stream = io.StringIO(" Date , Description , Amount \n2026-11-01,RENT,-1.00\n")
        self.assertEqual(len(parsers.parse_csv(stream, "generic")), 1)

    def test_blank_rows_are_skipped(self):
        stream = io.StringIO(
            "Date,Description,Amount\n"
            "2026-11-01,A,-1.00\n"
            "\n"
            ",,\n"
            "  ,  ,  \n"
            "2026-11-02,B,-2.00\n"
        )

        result = parsers.parse_csv(stream, "generic")

        self.assertEqual([t.description for t in result], ["A", "B"])

    def test_extra_columns_are_ignored(self):
        stream = io.StringIO("Date,Description,Amount\n2026-11-01,A,-1.00,extra,stuff\n")
        self.assertEqual(len(parsers.parse_csv(stream, "generic")), 1)

    def test_missing_required_column_raises_clear_error(self):
        stream = io.StringIO("Posting Date,Description\n11/02/2026,STARBUCKS\n")
        with self.assertRaisesRegex(ParseError, "missing required column.*chase: Amount"):
            parsers.parse_csv(stream, "chase")

    def test_empty_file_raises(self):
        with self.assertRaisesRegex(ParseError, "empty"):
            parsers.parse_csv(io.StringIO(""), "chase")

    def test_header_only_file_gives_no_transactions(self):
        self.assertEqual(parsers.parse_csv(io.StringIO(CHASE_HEADER), "chase"), [])

    def test_bad_row_error_names_the_line(self):
        stream = io.StringIO(
            "Date,Description,Amount\n2026-11-01,A,-1.00\n2026-11-02,B,oops\n"
        )
        with self.assertRaisesRegex(ParseError, r"^line 3: invalid amount 'oops'"):
            parsers.parse_csv(stream, "generic")

    def test_blank_description_raises(self):
        stream = io.StringIO("Date,Description,Amount\n2026-11-01,  ,-1.00\n")
        with self.assertRaisesRegex(ParseError, "description is blank"):
            parsers.parse_csv(stream, "generic")

    def test_debit_and_credit_both_present_raises(self):
        stream = io.StringIO(
            "Transaction Date,Description,Debit,Credit\n2026-11-04,X,1.00,2.00\n"
        )
        with self.assertRaisesRegex(ParseError, "both a debit and a credit"):
            parsers.parse_csv(stream, "capitalone")

    def test_neither_debit_nor_credit_raises(self):
        stream = io.StringIO("Transaction Date,Description,Debit,Credit\n2026-11-04,X,,\n")
        with self.assertRaisesRegex(ParseError, "neither a debit nor a credit"):
            parsers.parse_csv(stream, "capitalone")


class ParseFileTests(unittest.TestCase):
    def test_reads_file_through_open(self):
        contents = "Date,Description,Amount\n2026-11-01,RENT,-1200.00\n"
        with patch("builtins.open", mock_open(read_data=contents)) as mocked:
            result = parsers.parse_file("bank.csv", "generic")

        mocked.assert_called_once_with("bank.csv", encoding="utf-8-sig", newline="")
        self.assertEqual(result[0].description, "RENT")

    def test_missing_file_raises_parse_error(self):
        with patch("builtins.open", side_effect=FileNotFoundError(2, "No such file")):
            with self.assertRaisesRegex(ParseError, "cannot read nope.csv: No such file"):
                parsers.parse_file("nope.csv", "generic")

    def test_binary_file_raises_parse_error(self):
        error = UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")
        with patch("builtins.open", side_effect=error):
            with self.assertRaisesRegex(ParseError, "not a UTF-8 text file"):
                parsers.parse_file("photo.jpg", "generic")


if __name__ == "__main__":
    unittest.main()
