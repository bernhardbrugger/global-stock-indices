import unittest
import pandas as pd
from update import changes, extract


class Checks(unittest.TestCase):
    def parse(self, symbols):
        return extract(pd.DataFrame({"Ticker": symbols, "Company": ["Issuer"]*len(symbols)}), 2, 2, "US")

    def test_baseline(self):
        rows = self.parse(["B", "A[1]"])
        self.assertEqual(rows[0]["symbol"], "A")
        self.assertEqual(changes([], rows), [])
        self.assertEqual(changes(rows, rows), [])

    def test_delta(self):
        events = changes(self.parse(["A","B"]), self.parse(["B","C"]))
        self.assertEqual([x["symbol"] for x in events], ["A","C"])

    def test_reject(self):
        for symbols in [["A"], ["A","A"], ["A","=1"]]:
            with self.assertRaises(ValueError):
                self.parse(symbols)

    def test_churn(self):
        with self.assertRaises(ValueError):
            changes([dict(symbol=x,name=x) for x in "ABCDEF"], [])

    def test_equal_name_and_ticker(self):
        table = pd.DataFrame({"Symbol":["IBM", ""], "Security":["IBM", ""]})
        self.assertEqual(extract(table, 1, 1, "US")[0]["name"], "IBM")
