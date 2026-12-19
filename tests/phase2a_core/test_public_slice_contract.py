"""Direct checks for the core interfaces introduced by the public slice."""

import unittest

from benchmark.contracts import ContractError
from benchmark.queries import WorkMeter
from benchmark.sandbox import PublicQueries, public_task_card
from benchmark.simulation import fcfs_plan
from benchmark.verifier import verify_l3

from fixtures import card, golden, navigation_context, notice, regulation, scene, ts
from test_verifiers import l3, snapshot


class PublicSliceContract(unittest.TestCase):
    def test_bridge_only_navigation_context(self):
        context = navigation_context()
        bridge_vessel = context["vessels"][1]
        bridge_vessel["lock_id"] = None
        public = {**card("L3"), "navigation_context": context}
        self.assertIsNone(public_task_card(public)["navigation_context"]["vessels"][1]["lock_id"])
        del bridge_vessel["bridge"]
        with self.assertRaises(ContractError):
            public_task_card(public)

    def test_nullable_signature_preserves_required_key_and_clock_order(self):
        for field, row in (("regulation_clauses", regulation("REG", ts(5), ts(6))),
                           ("navigation_notices", notice("NOTICE", ts(5), ts(6), ts(9)))):
            with self.subTest(field=field):
                data = scene()
                data[field] = [row]
                row["signed_at_utc"] = None
                shot = snapshot(data, ts(8))
                projected = shot.rules if field == "regulation_clauses" else shot.notices
                self.assertIsNone(projected[0]["signed_at_utc"])
                row["signed_at_utc"] = ts(5, 1)
                with self.assertRaises(ContractError):
                    snapshot(data, ts(8))
                del row["signed_at_utc"]
                with self.assertRaises(KeyError):
                    snapshot(data, ts(8))

    def test_physically_feasible_delay_over_cap_is_rejected(self):
        data, author = golden(flood=False)
        shot = snapshot(data, ts(6))
        actions = fcfs_plan(PublicQueries(shot, WorkMeter(8000)), 120)
        verdict = verify_l3(l3(actions), author, [], shot)
        self.assertEqual((verdict.delay, verdict.hard_gate, verdict.utility_score), (105, 1, 0))
        self.assertEqual((verdict.passed, verdict.error_layer, verdict.codes),
                         (False, "E4", ("DELAY_CAP_EXCEEDED",)))
