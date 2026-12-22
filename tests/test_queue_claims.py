import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import tempfile
from threading import Barrier
import unittest
from unittest.mock import patch

from stock_pipeline import asset_ranges
from stock_pipeline.queue_claims import QueueClaims, REF, digest, queue_key
from stock_pipeline.registry import Registry
from stock_pipeline.queue_ids import prepare_queue_asset_ids
from stock_pipeline.contracts import ContractError
from tests.test_queue_ids import background, queue


def git(root, *args):
    return subprocess.check_output(["git", *args], cwd=root, text=True, stderr=subprocess.PIPE)


class DeviceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_platform_ranges_and_exhaustion(self):
        for system, low, high in [("darwin", 1000000, 4999999), ("win32", 5000000, 8999999),
                                  ("linux", 9000000, 9999999)]:
            with patch.object(asset_ranges, "sys") as platform:
                platform.platform = system
                root = self.root / system
                db = root / "data/test.sqlite"
                with Registry(db) as registry:
                    self.assertEqual(registry.allocate_asset_id(), f"AST{low}")
                    with registry.connection:
                        registry.connection.execute("UPDATE id_allocator SET next_number=?", (high,))
                    file = root / "new.json"
                    before = json.dumps(queue(background("A"), background("B")))
                    file.write_text(before)
                    with self.assertRaisesRegex(ContractError, "range exhausted"):
                        prepare_queue_asset_ids(file, root, db)
                    self.assertEqual(file.read_text(), before)
                    self.assertEqual(registry.allocate_asset_id(), f"AST{high}")
                    with self.assertRaisesRegex(ValueError, "range exhausted"):
                        registry.allocate_asset_id()

    def test_foreign_queue_does_not_raise_local_counter(self):
        path = self.root / "queues/incoming"
        path.mkdir(parents=True)
        (path / "foreign.json").write_text(json.dumps(queue(background("A", asset_id="AST8000012"))))
        file = path / "new.json"
        file.write_text(json.dumps(queue(background("B"), run_id="TF_B")))
        with patch.object(asset_ranges, "bounds", return_value=(1000000, 4999999)):
            self.assertEqual(prepare_queue_asset_ids(file, self.root, self.root/"db"), ["AST1000000"])


class ClaimsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("stock_pipeline.queue_claims._expected_github_remote", return_value=True))
        self.remote = self.root / "remote.git"
        git(self.root, "init", "--bare", str(self.remote))
        self.clients = [self.root/"mac", self.root/"win"]
        for path in self.clients:
            git(self.root, "init", str(path))
            git(path, "remote", "add", "origin", str(self.remote))

    def test_race_resume_and_privacy(self):
        q = queue(background("Private design"))
        barrier = Barrier(2)

        def compete(path):
            with Registry(path/"db") as registry:
                claims = QueueClaims(path, registry)
                claims.refresh()
                barrier.wait(timeout=10)
                return claims.acquire(q)

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(compete, self.clients))
        self.assertEqual(sum(results), 1)
        for path, won in zip(self.clients, results):
            with Registry(path/"db") as registry:
                claims = QueueClaims(path, registry)
                self.assertEqual(claims.acquire(q), won)
                self.assertEqual(claims.recover(q["run_id"]), won)
                other = queue(background("Private design", asset_id="AST7000000"), run_id="TF_other")
                self.assertFalse(claims.acquire(other))
        ledger = git(self.remote, "show", REF+":claims.json")
        self.assertNotIn("Private design", ledger)
        self.assertNotIn(q["run_id"], ledger)
        self.assertNotIn("refs/heads/main", git(self.remote, "show-ref"))

    def test_parallel_different_queues_and_offline(self):
        a, b = self.clients
        with Registry(a/"db") as ra, Registry(b/"db") as rb:
            ca, cb = QueueClaims(a, ra), QueueClaims(b, rb)
            ca.refresh()
            cb.refresh()
            self.assertTrue(ca.acquire(queue(background("A"))))
            self.assertTrue(cb.acquire(queue(background("B"), run_id="TF_B")))
            self.assertFalse(cb.acquire(queue(background("A"))))
            git(a, "remote", "remove", "origin")
            with self.assertRaises(RuntimeError):
                QueueClaims(a, ra).acquire(queue(background("C"), run_id="TF_C"))

    def test_reopen_windows_claims_ledger_and_preserve_existing_owner(self):
        first, second = self.clients
        claimed = queue(background("Previously claimed"))
        run_id = claimed["run_id"]
        with Registry(first / "db") as registry:
            writer = QueueClaims(self.remote, registry)
            owner = digest([writer.device, run_id])
            expected = {queue_key(claimed): owner, digest(["run", run_id]): owner}
            blob = writer.git("hash-object", "-w", "--stdin", data=json.dumps(expected).encode("utf-8"))
            tree = writer.git("mktree", "-z", data=f"100644 blob {blob}\tclaims.json\r\0".encode("ascii"))
            tip = writer.git("commit-tree", tree, "-m", "Legacy Windows claim")
            writer.git("update-ref", REF, tip)

        with Registry(first / "db") as registry:
            reopened = QueueClaims(first, registry)
            self.assertTrue(reopened.acquire(claimed))
            self.assertEqual(reopened.owners, expected)
        with Registry(second / "db") as registry:
            other = QueueClaims(second, registry)
            self.assertFalse(other.acquire(claimed))
        self.assertEqual(git(self.remote, "rev-parse", REF).strip(), tip)

        with Registry(second / "db") as registry:
            other = QueueClaims(second, registry)
            self.assertTrue(other.acquire(queue(background("New claim"), run_id="TF_new")))
        names = subprocess.check_output(["git", "ls-tree", "-z", "--name-only", REF], cwd=self.remote)
        self.assertEqual(names, b"claims.json\0")
        updated = json.loads(git(self.remote, "show", REF + ":claims.json"))
        self.assertEqual({key: updated[key] for key in expected}, expected)
        self.assertEqual(len(updated), len(expected) + 2)

    def test_transformed_queues_share_original_key(self):
        from stock_pipeline.manager_queues import QueueSource, unnumbered_variant
        q = queue(background("A"), background("B"))
        src = QueueSource(Path("q"), "q", run_id=q["run_id"], data=q)
        variant = unnumbered_variant(src, "TF_DREAMSTIME_", [0])
        self.assertEqual(variant.claim_key, queue_key(q))
        self.assertEqual(unnumbered_variant(variant, "TF_LOCAL_").claim_key, queue_key(q))
