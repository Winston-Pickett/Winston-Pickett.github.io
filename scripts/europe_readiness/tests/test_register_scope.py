"""Regression controls for the approved dated-only European register scope."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import publish


class RegisterScopeTests(unittest.TestCase):
    def setUp(self):
        self.records = [dict(id=rid, eligibility="dated", count_contribution=1,
                             date="2026-12-01", primary_register=kind)
                        for rid, kind in (("INC-001", "Incident"), ("RDY-001", "Readiness"),
                                          ("STR-001", "Strategic"))]
        self.records.append(dict(id="OLD-001", eligibility="continuing_impact", count_contribution=0))
        self.text = ("Continuing impacts: OLD-001\nAppendix A | Incident register\nINC-001\n"
                     "Appendix B | Readiness register\nRDY-001\nAppendix C | Strategic register\n"
                     "STR-001\nAppendix D | Sources and method\nHistorical reference OLD-001")

    def check(self, text):
        publish.validate_dated_register_scope(text, self.records, "2026-10-21", "2026-12-19")

    def test_context_allowed(self):
        self.check(self.text)

    def test_noncounted_in_register_rejected(self):
        with self.assertRaisesRegex(ValueError, "Non-counted"):
            self.check(self.text.replace("INC-001", "INC-001 OLD-001"))

    def test_dated_only_in_context_rejected(self):
        with self.assertRaisesRegex(ValueError, "omits dated identities"):
            self.check("INC-001\n" + self.text.replace("INC-001", ""))

    def test_wrong_register_rejected(self):
        with self.assertRaisesRegex(ValueError, "omits dated identities"):
            self.check(self.text.replace("INC-001", "").replace("RDY-001", "RDY-001 INC-001"))

    def test_missing_boundary_rejected(self):
        with self.assertRaisesRegex(ValueError, "boundary"):
            self.check(self.text.replace("Appendix D | Sources and method", "Sources"))

    def test_duplicate_boundary_rejected(self):
        with self.assertRaisesRegex(ValueError, "boundary"):
            self.check("Appendix A | Incident register\n" + self.text)

    def test_out_of_order_boundary_rejected(self):
        with self.assertRaisesRegex(ValueError, "out of order"):
            self.check(self.text.replace("Appendix A | Incident register", "TEMP")
                       .replace("Appendix B | Readiness register", "Appendix A | Incident register")
                       .replace("TEMP", "Appendix B | Readiness register"))

    def test_invalid_count_rejected(self):
        self.records[-1]["count_contribution"] = 1
        with self.assertRaisesRegex(ValueError, "contribute"):
            self.check(self.text)

    def test_invalid_date_rejected(self):
        self.records[0]["date"] = "2026-10-20"
        with self.assertRaisesRegex(ValueError, "outside reporting window"):
            self.check(self.text)

    def test_partial_identifier_rejected(self):
        with self.assertRaisesRegex(ValueError, "omits dated identities"):
            self.check(self.text.replace("INC-001", "INC-001-extra"))
