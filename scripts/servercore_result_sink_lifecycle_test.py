import io
import json
import os
from pathlib import Path
import socket
import socketserver
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import servercore_result_sink as sink

class RecoveryLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.release = threading.Event()
        self.worker_exit = threading.Event()
        self.addCleanup(self.release.set)
        self.addCleanup(self.worker_exit.set)
        self.entered = threading.Event()
        self.calls = []
        self.errors = []
        self.path = str(Path(self.tmp.name)/"sink.sock")

    def start(self, *, blocking=False, target=None):
        suite = self
        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                value = self.rfile.readline(100)
                suite.calls.append(value)
                suite.entered.set()
                if blocking:
                    suite.release.wait(2)
                try:
                    self.wfile.write(b"ack\n")
                except OSError:
                    pass
        self.server = sink.Server(self.path, Handler)
        self.worker = threading.Thread(target=target or self.worker_exit.wait, daemon=True)
        if hasattr(self.server, "bind_publisher"):
            self.server.bind_publisher(self.worker)
        else:
            self.server.publisher_thread = self.worker
        self.worker.start()
        def serve():
            try:
                self.server.serve_forever(poll_interval=.01)
            except sink.SinkError as exc:
                self.errors.append(str(exc))
        self.loop = threading.Thread(target=serve, daemon=True)
        self.loop.start()
        def cleanup():
            self.release.set()
            self.worker_exit.set()
            if self.loop.is_alive():
                self.server.shutdown()
            self.loop.join(2)
            self.worker.join(2)
            self.server.server_close()
        self.addCleanup(cleanup)

    def conn(self, value=b"query\n"):
        c=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        c.settimeout(1)
        c.connect(self.path)
        c.sendall(value)
        return c

    def kill_publisher(self):
        self.worker_exit.set()
        self.worker.join(1)
        self.assertFalse(self.worker.is_alive())

    def test_dead_publisher_stops_healthy_looking_socket_and_exits(self):
        self.start()
        with self.conn() as c:self.assertEqual(c.recv(100),b"ack\n")
        self.kill_publisher()
        self.loop.join(.6)
        self.assertFalse(self.loop.is_alive(),"dead publisher left UNIX socket serving")
        self.assertEqual(self.errors,["RESULT_PUBLISHER_THREAD_STOPPED"])

    def test_existing_handler_drains_and_new_connection_is_not_admitted(self):
        self.start(blocking=True)
        with self.conn(b"old\n") as old:
            self.assertTrue(self.entered.wait(1))
            self.kill_publisher()
            with self.conn(b"new\n") as new:
                try:reply=new.recv(100)
                except (ConnectionResetError,BrokenPipeError):reply=b""
                self.assertEqual(reply,b"")
            self.assertEqual(self.calls,[b"old\n"])
            self.assertTrue(self.loop.is_alive(),"already admitted handler was interrupted")
            self.release.set()
            self.assertEqual(old.recv(100),b"ack\n")
        self.loop.join(1)
        self.assertEqual(self.errors,["RESULT_PUBLISHER_THREAD_STOPPED"])

    def test_drain_deadline_closes_admission_for_stuck_handler(self):
        with patch.object(sink,"PUBLISHER_RECOVERY_DRAIN_SECONDS",.1,create=True):
            self.start(blocking=True)
            with self.conn(b"old\n"):
                self.assertTrue(self.entered.wait(1))
                self.kill_publisher()
                self.loop.join(.7)
                self.assertFalse(self.loop.is_alive())
                self.assertEqual(self.calls,[b"old\n"])
                self.assertEqual(self.errors,["RESULT_PUBLISHER_RECOVERY_DRAIN_DEADLINE"])
                self.release.set()

    def test_normal_shutdown_has_no_recovery_failure(self):
        self.start()
        with self.conn() as c:self.assertEqual(c.recv(100),b"ack\n")
        self.server.shutdown()
        self.loop.join(1)
        self.assertEqual(self.errors,[])
        self.assertTrue(self.worker.is_alive())

    def test_unexpected_publication_failure_preserves_pending_record_and_no_replay(self):
        rid="req_"+"a"*24
        record={"schema":sink.RECORD_SCHEMA,"request_id":rid,"state":"PASS","exit_code":0,
                "host_sha":"c"*40,"expected_sha":"c"*40,"command_id":"host.command",
                "stdout":"test evidence","stderr":"","duration_ms":1}
        sink.accept_record(record,result_dir=self.tmp.name)
        p=sink.record_path(rid,self.tmp.name)
        before=p.read_bytes()
        calls=[]
        def fatal(request_id,**kw):
            calls.append(request_id)
            raise RuntimeError("simulated unknown POST outcome with sensitive detail")
        started=threading.Event()
        def worker():
            started.wait(1)
            if hasattr(sink,"run_publisher"):
                sink.run_publisher(result_dir=self.tmp.name,runner=lambda *a: self.fail("external runner"),interval=.01)
            else:
                try:sink.publisher_loop(result_dir=self.tmp.name,runner=lambda *a: self.fail("external runner"),interval=.01)
                except RuntimeError:pass
        with patch.object(sink,"recover_accepted_host_results"),patch.object(sink,"publish_record",side_effect=fatal),redirect_stdout(io.StringIO()) as logs:
            self.start(target=worker)
            started.set()
            self.worker.join(1)
            self.loop.join(.6)
            self.assertFalse(self.loop.is_alive())
            self.assertEqual(self.errors,["RESULT_PUBLISHER_THREAD_STOPPED"])
            self.assertEqual(calls,[rid])
            self.assertEqual(p.read_bytes(),before)
            self.assertEqual(sink.pending_ids(self.tmp.name),[rid])
            self.assertNotIn("sensitive detail",logs.getvalue())

if __name__=="__main__":unittest.main()
