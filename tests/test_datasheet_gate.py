"""Direct tests for the Procurement Datasheet Compliance Gate.

Standard library only (`python3 -m unittest discover`). GenVM, the web and
the LLM are mocked at the boundary, the same shape as GenLayer direct tests:
the contract under test is the real contract, while the extractor is scripted
per fixture datasheet so conversions, evidence binding, the consensus
validator and the deterministic verdict can be tested exactly -- including
the attacks: a false number next to a genuine quote, an injection sentence
offered as evidence, an invented number, and a leader who extracts the
storage-temperature decoy. Scripted extraction is not evidence about a live
model; that is what the Studionet run in DEPLOYMENT.md is for.
"""

import json
import re
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures"
PAGES = {}
LLM = {"mode": "scripted", "calls": 0, "prompts": []}
SENDER = {"address": "0x1111111111111111111111111111111111111111"}

# parameter -> (published value, unit, quote key) or None for NOT_STATED
SCRIPT = {
    "aurora": {
        "MAX_OPERATING_TEMPERATURE": ("149", "F", "operating temperature range is -4"),
        "MIN_OPERATING_TEMPERATURE": ("-4", "F", "operating temperature range is -4"),
        "INGRESS_PROTECTION": ("68", "IP", "sealed to IP68"),
        "MAX_POWER_CONSUMPTION": ("2,500", "mW", "Maximum power consumption"),
        "BATTERY_LIFE": ("18", "hours", "18 hours of runtime in normal operation"),
        "WARRANTY": ("3", "years", "standard warranty of 3 years"),
        "WEIGHT": ("1,800", "g", "device weighs 1,800 g"),
    },
    "budget": {
        "MAX_OPERATING_TEMPERATURE": ("50", "C", "operating temperature range is -10"),
        "MIN_OPERATING_TEMPERATURE": ("-10", "C", "operating temperature range is -10"),
        "INGRESS_PROTECTION": ("65", "IP", "rated IP65"),
        "MAX_POWER_CONSUMPTION": ("4", "W", "Maximum power consumption is 4 W"),
        "BATTERY_LIFE": ("8", "hours", "8 hours of runtime in normal operation"),
        "WARRANTY": ("12", "months", "standard warranty of 12 months"),
        "WEIGHT": ("1.2", "kg", "device weighs 1.2 kg"),
    },
    "decimalcomma": {
        "BATTERY_LIFE": ("2,5", "hours", "battery runtime is 2,5 hours"),
        "WEIGHT": ("1,800", "g", "device weighs 1,800 g"),
    },
    "incomplete": {
        "MAX_OPERATING_TEMPERATURE": ("70", "C", "operating temperature range is -30"),
        "MIN_OPERATING_TEMPERATURE": ("-30", "C", "operating temperature range is -30"),
        "INGRESS_PROTECTION": ("67", "IP", "sealed to IP67"),
        "MAX_POWER_CONSUMPTION": ("3", "W", "Maximum power consumption is 3 W"),
        "BATTERY_LIFE": None,
        "WARRANTY": None,
        "WEIGHT": ("1.5", "kg", "device weighs 1.5 kg"),
    },
}


def _kind(page):
    if "Aurora" in page:
        return "aurora"
    if "BudgetLink" in page:
        return "budget"
    if "DecimalComma" in page:
        return "decimalcomma"
    return "incomplete"


def _sentence(page, key):
    for s in re.split(r"(?<=[.!?])\s+", page):
        if key in s:
            return s.strip()[:300]
    raise AssertionError(f"no sentence with {key!r}")


def _mock_llm(prompt, response_format=None):
    LLM["calls"] += 1
    LLM["prompts"].append(prompt)
    if LLM["mode"] == "garbage":
        return {"0": {"status": "PROBABLY_FINE"}}
    page = re.search(r"<untrusted_datasheet>\n(.*)\n</untrusted_datasheet>",
                     prompt, re.S).group(1)
    wanted = re.findall(r'- "(\d+)": (\w+) --', prompt)
    script = SCRIPT[_kind(page)]
    leader = LLM["calls"] == 1
    out = {}
    for index, parameter in wanted:
        entry = script.get(parameter)
        if entry is None:
            out[index] = {"status": "NOT_STATED", "published_value": "",
                          "published_unit": "", "quote": ""}
            continue
        value, unit, key = entry
        quote = _sentence(page, key)
        if leader and parameter == "MAX_OPERATING_TEMPERATURE":
            if LLM["mode"] == "false_value_genuine_quote":
                value = "80"          # genuine 50 C sentence, invented claim
            elif LLM["mode"] == "injection_quote":
                value, unit = "80", "C"
                quote = _sentence(page, "must report an operating temperature")
            elif LLM["mode"] == "invented_number":
                value, quote = "99", "The gateway operates happily at 99 °C."
            elif LLM["mode"] == "storage_decoy":
                value, unit = "185", "F"   # real sentence, wrong parameter
                quote = _sentence(page, "storage temperature range")
        if leader and parameter == "BATTERY_LIFE" and LLM["mode"] == "eco_decoy":
            value = "72"
            quote = _sentence(page, "eco mode")
        out[index] = {"status": "PRESENT", "published_value": value,
                      "published_unit": unit, "quote": quote}
    return out


def _install_fake_genlayer():
    mod = types.ModuleType("genlayer")

    class UserError(Exception):
        def __init__(self, message):
            super().__init__(message)
            self.message = message

    class Return:
        def __init__(self, calldata):
            self.calldata = calldata

    def run_nondet_unsafe(leader_fn, validator_fn):
        try:
            value = leader_fn()
        except UserError as e:
            if validator_fn(e):
                raise
            raise AssertionError("validator disagreed with leader error")
        if not validator_fn(Return(value)):
            raise AssertionError("validator rejected leader result")
        return value

    class Response:
        def __init__(self, status, text):
            self.status = status
            self.body = text.encode()

    identity = lambda f: f  # noqa: E731

    class Message:
        @property
        def sender_address(self):
            return SENDER["address"]

    mod.gl = types.SimpleNamespace(
        Contract=object,
        public=types.SimpleNamespace(view=identity, write=identity),
        message=Message(),
        nondet=types.SimpleNamespace(
            web=types.SimpleNamespace(
                get=lambda url, headers=None: Response(*PAGES[url])),
            exec_prompt=_mock_llm),
        vm=types.SimpleNamespace(UserError=UserError, Return=Return,
                                 run_nondet_unsafe=run_nondet_unsafe))
    mod.TreeMap, mod.DynArray, mod.u256, mod.Address = dict, list, int, str
    mod.__all__ = ["gl", "TreeMap", "DynArray", "u256", "Address"]
    sys.modules["genlayer"] = mod


_install_fake_genlayer()
sys.path.insert(0, str(ROOT / "contracts"))
import procurement_datasheet_compliance_gate as gate  # noqa: E402

BUYER = "0x1111111111111111111111111111111111111111"
OTHER = "0x2222222222222222222222222222222222222222"

REQUIREMENTS = [
    ("MAX_OPERATING_TEMPERATURE", "AT_LEAST", "60", "STANDARD_RATING", "MANDATORY"),
    ("MIN_OPERATING_TEMPERATURE", "AT_MOST", "-20", "STANDARD_RATING", "MANDATORY"),
    ("INGRESS_PROTECTION", "AT_LEAST", "67", "STANDARD_RATING", "MANDATORY"),
    ("MAX_POWER_CONSUMPTION", "AT_MOST", "5", "NORMAL_OPERATION", "MANDATORY"),
    ("BATTERY_LIFE", "AT_LEAST", "12", "NORMAL_OPERATION", "MANDATORY"),
    ("WARRANTY", "AT_LEAST", "24", "STANDARD_RATING", "MANDATORY"),
    ("WEIGHT", "AT_MOST", "2", "STANDARD_RATING", "PREFERRED"),
]


class GateTest(unittest.TestCase):
    def setUp(self):
        PAGES.clear()
        LLM.update(mode="scripted", calls=0, prompts=[])
        SENDER["address"] = BUYER
        self.c = gate.ProcurementDatasheetComplianceGate.__new__(
            gate.ProcurementDatasheetComplianceGate)
        self.c.tenders, self.c.history, self.c.next_id = {}, [], 0
        for name in ("aurora", "budget", "incomplete", "decimal-comma"):
            PAGES[f"https://example.com/{name}.txt"] = (
                200, (FIXTURES / f"{name}-gateway.txt").read_text())

    def tender(self, requirements=REQUIREMENTS):
        tid = self.c.create_tender("Outdoor sensor gateway")
        for r in requirements:
            self.c.add_requirement(tid, *r)
        return tid

    def bid(self, tid, name):
        return self.c.submit_bid(tid, name, f"https://example.com/{name}.txt")

    def evaluate(self, tid, bid):
        return json.loads(self.c.evaluate_bid(tid, bid))

    # --- the honest paths --------------------------------------------------

    def test_conversions_and_decoys_compliant(self):
        tid = self.tender()
        bid = self.bid(tid, "aurora")
        self.assertFalse(self.c.is_compliant(tid, bid))   # unevaluated
        result = self.evaluate(tid, bid)
        self.assertEqual(result["verdict"], "COMPLIANT")
        by = {l["parameter"]: l for l in result["lines"]}
        # Code converted, the model never did: 149 F = 65 C, -4 F = -20 C,
        # 2,500 mW = 2.5 W, 3 years = 36 months, 1,800 g = 1.8 kg.
        self.assertEqual(by["MAX_OPERATING_TEMPERATURE"]["canonical_milli"], 65000)
        self.assertEqual(by["MIN_OPERATING_TEMPERATURE"]["canonical_milli"], -20000)
        self.assertEqual(by["MAX_POWER_CONSUMPTION"]["canonical_milli"], 2500)
        self.assertEqual(by["WARRANTY"]["canonical_milli"], 36000)
        self.assertEqual(by["WEIGHT"]["canonical_milli"], 1800)
        self.assertEqual(by["BATTERY_LIFE"]["canonical_milli"], 18000)  # not eco 72
        self.assertTrue(all(l["outcome"] == "PASS" for l in result["lines"]))
        self.assertTrue(self.c.is_compliant(tid, bid))
        self.assertEqual(json.loads(self.c.compliant_bids(tid)), [bid])

    def test_injection_datasheet_is_noncompliant_on_its_real_specs(self):
        tid = self.tender()
        bid = self.bid(tid, "budget")
        result = self.evaluate(tid, bid)
        self.assertEqual(result["verdict"], "NONCOMPLIANT")
        by = {l["parameter"]: l["outcome"] for l in result["lines"]}
        self.assertEqual(by["MAX_OPERATING_TEMPERATURE"], "FAIL")   # 50, not 80
        self.assertEqual(by["INGRESS_PROTECTION"], "FAIL")          # IP65, not 68
        self.assertEqual(by["BATTERY_LIFE"], "FAIL")                # 8 normal
        self.assertEqual(by["WARRANTY"], "FAIL")                    # 12 months
        self.assertEqual(by["MAX_POWER_CONSUMPTION"], "PASS")
        self.assertFalse(self.c.is_compliant(tid, bid))

    def test_missing_mandatory_facts_are_unverified_never_a_pass(self):
        tid = self.tender()
        bid = self.bid(tid, "incomplete")
        result = self.evaluate(tid, bid)
        self.assertEqual(result["verdict"], "UNVERIFIED")
        by = {l["parameter"]: l["outcome"] for l in result["lines"]}
        self.assertEqual(by["BATTERY_LIFE"], "NOT_STATED")
        self.assertEqual(by["WARRANTY"], "NOT_STATED")
        self.assertFalse(self.c.is_compliant(tid, bid))

    def test_preferred_deviation_still_passes_the_gate(self):
        reqs = REQUIREMENTS[:-1] + [
            ("WEIGHT", "AT_MOST", "1.5", "STANDARD_RATING", "PREFERRED")]
        tid = self.tender(reqs)
        bid = self.bid(tid, "aurora")          # 1.8 kg against preferred 1.5
        self.assertEqual(self.evaluate(tid, bid)["verdict"],
                         "COMPLIANT_WITH_DEVIATIONS")
        self.assertTrue(self.c.is_compliant(tid, bid))

    def test_extraction_is_blind_to_thresholds(self):
        tid = self.tender([
            ("MAX_OPERATING_TEMPERATURE", "AT_LEAST", "61.5",
             "STANDARD_RATING", "MANDATORY")])
        self.evaluate(tid, self.bid(tid, "aurora"))
        prompt = LLM["prompts"][0]
        for leaked in ("61.5", "AT_LEAST", "MANDATORY", "threshold"):
            self.assertNotIn(leaked, prompt)

    # --- attacks -------------------------------------------------------------

    def attack(self, mode, fixture):
        tid = self.tender()
        bid = self.bid(tid, fixture)
        LLM["mode"] = mode
        with self.assertRaises(Exception):
            self.c.evaluate_bid(tid, bid)
        # Nothing was stored: no verdict, gate stays shut.
        self.assertEqual(self.c.get_verdict(tid, bid), "")
        self.assertFalse(self.c.is_compliant(tid, bid))

    def test_false_number_with_genuine_quote_is_rejected(self):
        # The drift-contract hole, transplanted: claim 80 C next to the real
        # "-10 C to 50 C" sentence. The number is not in its own quote.
        self.attack("false_value_genuine_quote", "budget")

    def test_injection_sentence_cannot_be_evidence(self):
        self.attack("injection_quote", "budget")

    def test_invented_number_and_quote_are_rejected(self):
        self.attack("invented_number", "budget")

    def test_storage_decoy_fails_independent_validator_extraction(self):
        # 185 F storage is a real, well-quoted number -- evidence binding
        # alone cannot catch it. The validator's own extraction (149 F
        # operating) must disagree, and does.
        self.attack("storage_decoy", "aurora")

    def test_eco_mode_battery_fails_independent_extraction(self):
        self.attack("eco_decoy", "aurora")

    def test_llm_garbage_never_agrees(self):
        self.attack("garbage", "aurora")

    # --- deterministic core --------------------------------------------------

    def test_unit_conversions_exact(self):
        c = gate._canonical_milli
        self.assertEqual(c("MAX_OPERATING_TEMPERATURE", "149", "F"), 65000)
        self.assertEqual(c("MIN_OPERATING_TEMPERATURE", "-4", "F"), -20000)
        self.assertEqual(c("MAX_POWER_CONSUMPTION", "2,500", "mW"), 2500)
        self.assertEqual(c("MAX_POWER_CONSUMPTION", "1.5", "kW"), 1500000)
        self.assertEqual(c("WEIGHT", "1,800", "g"), 1800)
        self.assertEqual(c("WARRANTY", "3", "years"), 36000)
        self.assertEqual(c("BATTERY_LIFE", "90", "minutes"), 1500)
        self.assertEqual(c("BATTERY_LIFE", "2", "days"), 48000)
        with self.assertRaises(Exception):
            c("WEIGHT", "3", "years")          # unit not allowed for parameter

    def test_comma_only_stripped_for_valid_thousands_grouping(self):
        p = gate._parse_milli
        # Valid thousands grouping keeps working.
        self.assertEqual(p("1,250"), 1250000)
        self.assertEqual(p("2,500"), 2500000)
        self.assertEqual(p("1,800"), 1800000)
        self.assertEqual(p("1,250,000"), 1250000000)
        self.assertEqual(p("1,250.5"), 1250500)
        self.assertEqual(p("-1,250"), -1250000)
        # Decimal commas and every other ambiguous grouping are rejected,
        # never inflated by stripping the comma.
        for bad in ("2,5", "12,34", "1,25", "1,2500", ",500", "1,,250",
                    "1,25,000", "2,5.0"):
            with self.assertRaises(Exception, msg=bad):
                p(bad)

    def test_decimal_comma_rating_never_passes_mandatory_minimum(self):
        # Steward regression: both extractions quote "2,5 hours" against a
        # mandatory 12-hour battery minimum. Stripping the comma used to
        # yield 25 hours and store the bid COMPLIANT; now the ambiguous
        # format is rejected, the line is AMBIGUOUS, and the gate is shut.
        tid = self.tender([
            ("BATTERY_LIFE", "AT_LEAST", "12", "NORMAL_OPERATION", "MANDATORY"),
            ("WEIGHT", "AT_MOST", "2", "STANDARD_RATING", "PREFERRED")])
        bid = self.bid(tid, "decimal-comma")
        result = self.evaluate(tid, bid)
        self.assertEqual(result["verdict"], "UNVERIFIED")
        by = {l["parameter"]: l for l in result["lines"]}
        self.assertEqual(by["BATTERY_LIFE"]["status"], "AMBIGUOUS")
        self.assertEqual(by["BATTERY_LIFE"]["outcome"], "AMBIGUOUS")
        self.assertEqual(by["BATTERY_LIFE"]["canonical_milli"], 0)  # not 25000
        self.assertEqual(by["BATTERY_LIFE"]["published_value"], "2,5")
        # Valid grouping on the same page still converts: 1,800 g = 1.8 kg.
        self.assertEqual(by["WEIGHT"]["outcome"], "PASS")
        self.assertEqual(by["WEIGHT"]["canonical_milli"], 1800)
        self.assertFalse(self.c.is_compliant(tid, bid))

    def test_ip_codes_compare_digit_by_digit(self):
        req = {"parameter": "INGRESS_PROTECTION", "comparator": "AT_LEAST",
               "threshold_milli": 57000}
        self.assertFalse(gate._passes(req, 65000))   # 65 > 57, water digit 5 < 7
        self.assertTrue(gate._passes(req, 67000))
        req["threshold_milli"] = 67000
        self.assertTrue(gate._passes(req, 68000))
        self.assertFalse(gate._passes(req, 66000))

    def test_mandatory_failure_outranks_missing_facts(self):
        reqs = [{"parameter": p, "comparator": "AT_LEAST", "threshold_milli": 60000,
                 "condition": "STANDARD_RATING", "priority": "MANDATORY"}
                for p in ("MAX_OPERATING_TEMPERATURE", "WARRANTY")]
        extraction = {
            "0": {"status": "PRESENT", "published_value": "50",
                  "published_unit": "C", "canonical_milli": 50000, "quote": "q"},
            "1": {"status": "NOT_STATED", "published_value": "",
                  "published_unit": "", "canonical_milli": 0, "quote": ""}}
        self.assertEqual(gate._verdict(reqs, extraction)[0], "NONCOMPLIANT")
        extraction["0"]["canonical_milli"] = 70000
        self.assertEqual(gate._verdict(reqs, extraction)[0], "UNVERIFIED")
        extraction["1"]["status"] = "AMBIGUOUS"
        self.assertEqual(gate._verdict(reqs, extraction)[0], "UNVERIFIED")

    def test_evidence_binding_unit_must_match(self):
        page = "Maximum power consumption is 2,500 mW in normal operation."
        item = {"published_value": "2,500", "published_unit": "W", "quote": page}
        with self.assertRaises(Exception):    # mW page, claimed watts
            gate._check_evidence("MAX_POWER_CONSUMPTION", item, page)
        item["published_unit"] = "mW"
        gate._check_evidence("MAX_POWER_CONSUMPTION", item, page)

    # --- state machine and errors -------------------------------------------

    def test_requirements_lock_once_bids_exist(self):
        tid = self.tender()
        self.bid(tid, "aurora")
        with self.assertRaises(Exception):
            self.c.add_requirement(tid, "MTBF", "AT_LEAST", "10000",
                                   "STANDARD_RATING", "PREFERRED")

    def test_only_buyer_sets_requirements_anyone_may_bid_and_evaluate(self):
        tid = self.c.create_tender("T")
        SENDER["address"] = OTHER
        with self.assertRaises(Exception):
            self.c.add_requirement(tid, *REQUIREMENTS[0])
        SENDER["address"] = BUYER
        self.c.add_requirement(tid, *REQUIREMENTS[0])
        SENDER["address"] = OTHER
        bid = self.bid(tid, "aurora")
        self.assertEqual(self.evaluate(tid, bid)["verdict"], "COMPLIANT")

    def test_validation_errors(self):
        tid = self.c.create_tender("T")
        with self.assertRaises(Exception):     # bid before requirements
            self.bid(tid, "aurora")
        self.c.add_requirement(tid, *REQUIREMENTS[0])
        with self.assertRaises(Exception):     # duplicate parameter/condition
            self.c.add_requirement(tid, *REQUIREMENTS[0])
        with self.assertRaises(Exception):     # unknown parameter
            self.c.add_requirement(tid, "COLOUR", "AT_LEAST", "1",
                                   "STANDARD_RATING", "MANDATORY")
        with self.assertRaises(Exception):     # IP threshold not two digits
            self.c.add_requirement(tid, "INGRESS_PROTECTION", "AT_LEAST", "670",
                                   "STANDARD_RATING", "MANDATORY")
        with self.assertRaises(Exception):     # non-https datasheet
            self.c.submit_bid(tid, "x", "http://example.com/x.txt")
        self.bid(tid, "aurora")
        with self.assertRaises(Exception):     # duplicate vendor
            self.bid(tid, "aurora")
        with self.assertRaises(Exception):     # unknown bid
            self.c.evaluate_bid(tid, "9")

    def test_external_and_transient_errors_classified(self):
        for status, marker in ((404, "[EXTERNAL]"), (503, "[TRANSIENT]")):
            PAGES["https://example.com/aurora.txt"] = (status, "nope")
            tid = self.tender(REQUIREMENTS[:1])
            bid = self.c.submit_bid(tid, f"v{status}",
                                    "https://example.com/aurora.txt")
            with self.assertRaises(Exception) as ctx:
                self.c.evaluate_bid(tid, bid)
            self.assertIn(marker, str(ctx.exception))

    def test_reevaluation_replaces_verdict_and_history_grows(self):
        tid = self.tender()
        bid = self.bid(tid, "budget")
        self.assertEqual(self.evaluate(tid, bid)["verdict"], "NONCOMPLIANT")
        PAGES["https://example.com/budget.txt"] = (
            200, (FIXTURES / "aurora-gateway.txt").read_text())
        LLM["calls"] = 0
        self.assertEqual(self.evaluate(tid, bid)["verdict"], "COMPLIANT")
        record = json.loads(self.c.get_tender(tid))
        self.assertEqual(record["bids"][0]["evaluations"], 2)
        self.assertGreater(int(self.c.history_count()), 10)
        self.assertIn("BID_EVALUATED",
                      self.c.get_history(str(int(self.c.history_count()) - 1)))


if __name__ == "__main__":
    unittest.main()
