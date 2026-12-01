import concurrent.futures
import tempfile
import threading
from pathlib import Path
import unittest
from scripts.servercore_terminal_parallel_scope import ExecutionBusy, execution_lock, normalize_resources

class ScopedExecutionTests(unittest.TestCase):
    def test_resources_are_canonical_nonempty_and_distinct(self):
        self.assertEqual(normalize_resources(["repo:z/a", "data:a/b"]), ["data:a/b", "repo:z/a"])
        for bad in (None, [], ["Repo:x/y"], ["repo:x/../y"], ["repo:x", "repo:x"], ["repo:x//y"]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                normalize_resources(bad)

    def exercise(self, first, second, *, same_request=False, repository=None, overlap=False):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            started, release, attempted, entered = [threading.Event() for _ in range(4)]
            def hold():
                with execution_lock(root/"global.lock", root/"ledger", "req_"+"a"*24,
                                    first, repository=repository):
                    started.set()
                    self.assertTrue(release.wait(5))
            def other():
                self.assertTrue(started.wait(5))
                attempted.set()
                with execution_lock(root/"global.lock", root/"ledger",
                                    "req_"+("a" if same_request else "b")*24,
                                    second, repository=repository):
                    entered.set()
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                a,b=pool.submit(hold),pool.submit(other)
                try:
                    self.assertTrue(attempted.wait(5))
                    if overlap: self.assertTrue(entered.wait(2))
                    else: self.assertFalse(entered.wait(.15))
                finally: release.set()
                a.result(5); b.result(5)
                self.assertTrue(entered.is_set())

    def test_disjoint_resources_overlap(self):
        self.exercise(["repo:a/x"], ["repo:b/y"], overlap=True)

    def test_same_resource_serializes(self):
        self.exercise(["repo:a/x"], ["repo:a/x"])

    def test_same_request_serializes_even_if_scope_changes(self):
        self.exercise(["repo:a/x"], ["repo:b/y"], same_request=True)

    def test_unscoped_writer_excludes_scoped(self):
        self.exercise(None, ["repo:b/y"])
        self.exercise(["repo:b/y"], None)

    def test_contabo_target_repo_is_implicitly_shared(self):
        self.exercise(["data:a/x"], ["data:b/y"], repository="Owner/Repo")

    def test_nonblocking_conflict_releases_partial_claim(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with execution_lock(root/"global", root/"ledger", "req_"+"a"*24, ["data:scope/a"]):
                with self.assertRaises(ExecutionBusy):
                    with execution_lock(root/"global", root/"ledger", "req_"+"b"*24,
                                        ["data:scope/b","data:scope/a"], wait=False):
                        self.fail("CONFLICT_ENTERED")
                with execution_lock(root/"global", root/"ledger", "req_"+"c"*24,
                                    ["data:scope/b"], wait=False):
                    pass

    def test_fifth_scoped_execution_waits(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            release=threading.Event()
            entered=[threading.Event() for _ in range(5)]
            def task(i):
                with execution_lock(root/"global",root/"ledger","req_"+str(i)*24,["data:scope-"+str(i)]):
                    entered[i].set()
                    self.assertTrue(release.wait(5))
            with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
                futures=[pool.submit(task,i) for i in range(4)]
                try:
                    for event in entered[:4]: self.assertTrue(event.wait(3))
                    futures.append(pool.submit(task,4))
                    self.assertFalse(entered[4].wait(.15))
                finally: release.set()
                for item in futures: item.result(5)
                self.assertTrue(entered[4].is_set())

if __name__=="__main__":
    unittest.main()
