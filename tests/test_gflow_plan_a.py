import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import gflow_plan_a as plan
from stock_pipeline import cron_runner, cron_scheduler, manager_lanes


class PlanATest(unittest.TestCase):
    def test_resume_and_slot_boundary(self):
        start = dt.datetime(2026, 12, 23, 5, tzinfo=plan.TZ)
        state = dict(slot=start.isoformat(), generated=24, used=24, due=0, model="nano3")
        deadline = start.timestamp() + 3600
        cooldown = dict(status="cooldown_403", cooldown_until_epoch=deadline)
        sizes = []

        def run(root, job, progress, lanes_runner):
            sizes.append(job.max_images)
            lanes_runner(emit=print)
            return dict(status="PAUSED_COOLDOWN")

        with tempfile.TemporaryDirectory() as folder, \
                patch.object(plan, "STATE", Path(folder) / "state.json"), \
                patch.object(plan, "profile", return_value="test"), \
                patch.object(cron_scheduler, "get_cron_job", return_value=cron_scheduler.CronJob()), \
                patch.object(cron_scheduler, "upsert_cron_job"), \
                patch.object(cron_runner, "run_cron_job", side_effect=run), \
                patch.object(manager_lanes, "run_lanes") as lanes:
            lanes.return_value = {"lanes": {"cloud": {"gflow_profile_status": [cooldown]}}}
            plan.save(state)
            plan.tick(start)
            plan.tick(start + dt.timedelta(minutes=59))
            self.assertEqual(sizes, [26])
            plan.tick(start + dt.timedelta(minutes=61))
            self.assertEqual(sizes, [26, 26])
            self.assertTrue(lanes.call_args.kwargs["skip_upload"])
            plan.tick(start + dt.timedelta(minutes=62))
            self.assertIsNone(json.loads(plan.STATE.read_text())["due"])
            plan.save(state)
            plan.tick(start + dt.timedelta(hours=11, minutes=49))
            self.assertEqual(len(sizes), 3)
            plan.tick(start + dt.timedelta(hours=12))
            self.assertEqual(sizes[-1], 50)

    def test_no_retry_without_deadline_or_for_other_errors(self):
        state = {"due": None}
        plan.schedule_403_retry(state, {"status": "cooldown_403"})
        plan.schedule_403_retry(state, {"status": "failed", "until": 10})
        self.assertIsNone(state["due"])
