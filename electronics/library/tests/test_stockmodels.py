"""stockmodels: the libs envelope a KiCad stock footprint takes when KiCad 10's library ships no model for it
(envelopes.toml `stock`, and `mpns` where one stock land carries parts of several heights)."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import stockmodels  # noqa: E402

HEAD = 'version = 1\n'


def entry(name, stock=None, mpns=None):
    t = f'[[envelope]]\nkey = "k"\nname = "{name}"\nland = "l"\ncite = "c"\nboxes = [{{ size = [1, 1, 1], at = [0, 0, 0] }}]\n'
    if stock:
        t += f'stock = "{stock}"\n'
    if mpns:
        t += "mpns = [%s]\n" % ", ".join(f'"{m}"' for m in mpns)
    return t


class StockModels(unittest.TestCase):
    def libs(self, text):
        root = tempfile.mkdtemp()
        os.makedirs(os.path.join(root, "kicad", "generator"))
        with open(os.path.join(root, "kicad", "generator", "envelopes.toml"), "w") as fh:
            fh.write(HEAD + text)
        return root

    def test_by_footprint(self):
        root = self.libs(entry("SOT-523", "Package_TO_SOT_SMD:SOT-523") + entry("L_Other"))
        self.assertEqual(stockmodels.model_for(root, "Package_TO_SOT_SMD:SOT-523"),
                         "${OPENDAP_KICAD_3DMODELS}/k.3dshapes/SOT-523.step")
        self.assertIsNone(stockmodels.model_for(root, "Capacitor_SMD:C_0402_1005Metric"))

    def test_by_mpn_on_a_shared_land(self):
        root = self.libs(entry("L_H1.2", "Inductor_SMD:L_X", ["A12"]) + entry("L_H2.1", "Inductor_SMD:L_X", ["A21", "B21"]))
        self.assertTrue(stockmodels.model_for(root, "Inductor_SMD:L_X", "A12").endswith("/L_H1.2.step"))
        self.assertTrue(stockmodels.model_for(root, "Inductor_SMD:L_X", "B21").endswith("/L_H2.1.step"))
        with self.assertRaises(ValueError):                       # a height-keyed land refuses a part it does not list
            stockmodels.model_for(root, "Inductor_SMD:L_X", "C30")

    def test_series_prefix(self):
        root = self.libs(entry("L_H1.2", "Inductor_SMD:L_X", ["XG12-*"]) + entry("L_H2.1", "Inductor_SMD:L_X", ["XG20-*"]))
        self.assertTrue(stockmodels.model_for(root, "Inductor_SMD:L_X", "XG12-221MEC").endswith("/L_H1.2.step"))
        self.assertTrue(stockmodels.model_for(root, "Inductor_SMD:L_X", "XG20-102MEC").endswith("/L_H2.1.step"))
        with self.assertRaises(ValueError):
            stockmodels.model_for(root, "Inductor_SMD:L_X", "XG15-471MEC")

    def test_bad_entries_refused(self):
        for text in (entry("A", mpns=["X"]),                                      # mpns without stock
                     entry("A", "Lib:F") + entry("B", "Lib:F"),                   # one stock land, two envelopes, no mpns
                     entry("A", "Lib:F", ["X"]) + entry("B", "Lib:F", ["X"]),     # one part on two envelopes
                     entry("A", "Lib:F", ["X"]) + entry("B", "Lib:F"),            # keyed and unkeyed mixed
                     entry("A", "Lib:F", ["X-*"]) + entry("B", "Lib:F", ["X-1*"]),  # overlapping series
                     entry("A", "Lib:F", ["*"]),                                  # a prefix that matches everything
                     entry("A", "NoColon")):                                       # not a footprint id
            with self.subTest(text=text), self.assertRaises(ValueError):
                stockmodels.validate(stockmodels.load(self.libs(text)))


if __name__ == "__main__":
    unittest.main()
