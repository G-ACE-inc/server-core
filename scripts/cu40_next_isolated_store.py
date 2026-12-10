"""Shared local atomic snapshot primitives and isolated test entry.
No live authority is inferred from a directory or file lock.
"""
from copy import deepcopy
import fcntl
from contextlib import contextmanager
import re
import stat
import json
import os
from pathlib import Path
import tempfile
from cu40_next_runtime import Conflict


class _AtomicFileStore:
    def __init__(self, root):
        original=Path(root).absolute()
        self.root=original.resolve(strict=True)
        if original!=self.root: raise Conflict('FIXTURE_ROOT_SYMLINK_DENIED')
        if not self.root.is_dir() or self.root.stat().st_uid != os.getuid():
            raise Conflict('FIXTURE_ROOT_INVALID')
        self.identity=(self.root.stat().st_dev,self.root.stat().st_ino)
        self.path=self.root/'snapshot.json'
        self.lock=self.root/'snapshot.lock'

    def _check_root(self):
        st=self.root.lstat()
        if (not stat.S_ISDIR(st.st_mode) or self.root.resolve(strict=True)!=self.root
                or (st.st_dev,st.st_ino)!=self.identity or st.st_uid!=os.getuid()
                or stat.S_IMODE(st.st_mode)&0o077):
            raise Conflict('PRIVATE_STATE_ROOT_INVALID')

    @staticmethod
    def _check_file(fd):
        st=os.fstat(fd)
        if (not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_nlink!=1
                or stat.S_IMODE(st.st_mode)&0o077):
            raise Conflict('PRIVATE_STATE_FILE_INVALID')

    def _locked(self):
        self._check_root()
        fd=os.open(self.lock,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        try:self._check_file(fd)
        except BaseException:os.close(fd);raise
        return os.fdopen(fd,'a+b')

    def _read_envelope(self):
        self._check_root()
        if self.path.is_symlink(): raise Conflict('SNAPSHOT_SYMLINK_DENIED')
        def pairs(items):
            value={}
            for key, item in items:
                if key in value: raise Conflict('DUPLICATE_STATE_KEY')
                value[key]=item
            return value
        def bad(value): raise Conflict('NONFINITE_STATE_VALUE')
        try:fd=os.open(self.path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        except FileNotFoundError:return None
        with os.fdopen(fd,'r',encoding='utf-8') as inp:
            self._check_file(inp.fileno())
            data=json.load(inp,object_pairs_hook=pairs,parse_constant=bad)
        if not isinstance(data,dict): raise Conflict('STATE_OBJECT_REQUIRED')
        return data

    def _read(self):
        data=self._read_envelope()
        return self._decode(data) if data is not None else {}

    def _decode(self,data): return data
    def _encode(self,value): return value
    def _validate_update(self,previous,value): pass

    def load(self):
        with self._locked() as handle:
            fcntl.flock(handle,fcntl.LOCK_SH)
            return deepcopy(self._read())

    def cas(self,expected_revision,value):
        with self._locked() as handle:
            fcntl.flock(handle,fcntl.LOCK_EX)
            previous=self._read()
            if type(expected_revision) is not int or type(value.get('revision')) is not int or previous.get('revision',-1)!=expected_revision or value.get('revision')!=expected_revision+1:
                raise Conflict('CAS_CONFLICT')
            self._validate_update(previous,value)
            self._write_locked(value)

    def _before_replace(self):
        self._check_root()

    def _write_locked(self,value):
        temp=None
        try:
            with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=self.root,delete=False) as out:
                temp=Path(out.name)
                json.dump(self._encode(value),out,ensure_ascii=False,separators=(',',':'),allow_nan=False)
                out.flush(); os.fsync(out.fileno())
            self._before_replace()
            os.replace(temp,self.path)
            fd=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY)
            try: os.fsync(fd)
            finally: os.close(fd)
        finally:
            if temp is not None: temp.unlink(missing_ok=True)

    @contextmanager
    def operation_lock(self,identifier):
        """Per-intent process lock; never an authorization receipt."""
        self._check_root()
        if not isinstance(identifier,str) or not re.fullmatch(r'next-[0-9a-f]{32}',identifier):
            raise Conflict('OPERATION_ID_INVALID')
        fd=os.open(self.root/(identifier+'.lock'),os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'a+b') as handle:
            self._check_file(handle.fileno())
            try: fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                yield False
                return
            yield True


class IsolatedStore(_AtomicFileStore):
    isolated_only=True
    def __init__(self,root):
        super().__init__(root)
        marker=self.root/'.cu40-next-test-only'
        if marker.is_symlink() or not marker.is_file() or marker.read_text()!='TEST ONLY\n':
            raise Conflict('TEST_ONLY_MARKER_REQUIRED')
