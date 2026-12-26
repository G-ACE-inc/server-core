"""Restore an existing isolated checkpoint using supplied original archives only.
No network, no installation or production admission. Never overwrite a live snapshot.
"""
import hashlib, io, json, os, stat, tempfile, time, zipfile
from pathlib import Path, PurePosixPath
from cu40_next_runtime import Conflict, digest


def sha(raw): return hashlib.sha256(raw).hexdigest()


def _safe(root, name):
    rel=PurePosixPath(name)
    if not name or rel.is_absolute() or '..' in rel.parts or '\\' in name or str(rel)!=name:
        raise Conflict('BOOTSTRAP_PATH_INVALID')
    p=root.joinpath(*rel.parts)
    if p.resolve()!=p or not p.is_relative_to(root): raise Conflict('BOOTSTRAP_PATH_INVALID')
    return p


def _archive(path, expected, inventory):
    raw=Path(path).read_bytes()
    if sha(raw)!=expected: raise Conflict('BOOTSTRAP_ARCHIVE_DIGEST_MISMATCH')
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        infos=z.infolist(); names=[i.filename for i in infos]
        if len(names)!=len(set(names)) or sum(i.file_size for i in infos)>32*1024*1024 or any(i.is_dir() or stat.S_ISLNK(i.external_attr>>16) for i in infos):
            raise Conflict('BOOTSTRAP_ARCHIVE_ENTRIES_INVALID')
        pins=json.loads(z.read(inventory)); data={n:z.read(n) for n in names}
        if set(pins)!=set(data)-{inventory} or any(sha(data[n])!=h for n,h in pins.items()):
            raise Conflict('BOOTSTRAP_INVENTORY_MISMATCH')
        return data


def _write_missing(root, name, raw):
    p=_safe(root,name)
    if p.exists():
        if not p.is_file() or p.read_bytes()!=raw: raise Conflict('BOOTSTRAP_EXISTING_FILE_CONFLICT')
        return False
    p.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    # No overwrite even if another process created the path since the check.
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=p.parent,delete=False) as f:
            tmp=Path(f.name); os.fchmod(f.fileno(),0o600); f.write(raw); f.flush(); os.fsync(f.fileno())
        os.link(tmp,p,follow_symlinks=False)
        fd=os.open(p.parent,os.O_DIRECTORY|os.O_RDONLY)
        try:os.fsync(fd)
        finally:os.close(fd)
    finally:
        if tmp is not None:tmp.unlink(missing_ok=True)
    return True


def restore(root, spec):
    """Supply exact artifact digests and the canonical snapshot locator. No discovery guess.
    Reuse existing files; mismatching local edits or a newer snapshot must not be overwritten.
    """
    from cu40_next_adapters import verify_adopted_manifest_authority, verify_adopted_source_tree
    start=time.monotonic(); base=Path(root).absolute()
    if base.resolve()!=base or not base.is_dir() or base.stat().st_uid!=os.getuid() or stat.S_IMODE(base.stat().st_mode)&0o077:
        raise Conflict('BOOTSTRAP_PRIVATE_ROOT_REQUIRED')
    unavailable=[{'role':k,'path':str(spec[k]),'sha256':spec[k+'_sha256']} for k in ('candidate','continuation') if not Path(spec[k]).is_file()]
    if unavailable:return {'kind':'AI_REQUIRED','missing_archives':unavailable,'network_calls':0}
    candidate=_archive(spec['candidate'],spec['candidate_sha256'],'candidate-sha256.json')
    continuation=_archive(spec['continuation'],spec['continuation_sha256'],'dogfood-continuation-sha256.json')
    overlap=set(candidate)&set(continuation)
    if any(candidate[n]!=continuation[n] for n in overlap):raise Conflict('BOOTSTRAP_ARCHIVE_OVERLAP_CONFLICT')
    files={**candidate,**continuation}; snapname=spec['snapshot_path']; snapraw=files[snapname]
    original=json.loads(snapraw)
    if (sha(snapraw)!=spec['snapshot_sha256'] or original['revision']!=spec['revision'] or original['owner_current']!=spec['owner_current'] or original['goal_identity']!=spec['goal_identity']):
        raise Conflict('BOOTSTRAP_SNAPSHOT_IDENTITY_MISMATCH')
    manifest=json.loads(candidate['adopted-source-manifest.json']);verify_adopted_manifest_authority(manifest)
    if manifest['owner_current']!=spec['owner_current']:raise Conflict('BOOTSTRAP_OWNER_MISMATCH')
    for n in files:_safe(base,n)
    for n in manifest['blobs']:_safe(base,n)
    existing=_safe(base,snapname);latest=original;newer=False
    if existing.exists() and existing.read_bytes()!=snapraw:
        from cu40_next_isolated_store import IsolatedStore
        latest=IsolatedStore(existing.parent).load()
        newer=(type(latest.get('revision')) is int and latest['revision']>original['revision']
               and all(latest.get(k)==original.get(k) for k in ('owner_current','goal_identity','goal_digest','goal_definition'))
               and {'revision':original['revision'],'sha256':digest(original)} in latest.get('revision_lineage',[]))
        if not newer:raise Conflict('BOOTSTRAP_EXISTING_STATE_REVIEW_REQUIRED')
        # A proven newer snapshot is never replaced by older candidate bytes.
        # Check that its correlated source inventory remains present; an
        # unsaved source change is preserved for the normal evidence review.
        refs=[o for o in latest.get('observations',{}).values() if o.get('kind')=='OBSERVED' and o.get('progress',{}).get('scope')=='LOCAL_REVALIDATION_NOT_FORMAL_ACCEPTANCE']
        source=max(refs,key=lambda o:o['observed_at'])['progress']['source'] if refs else {}
        missing_latest=sorted(n for n in source if n not in manifest['blobs'] and not _safe(base,n).is_file())
        if missing_latest:return {'kind':'AI_REQUIRED','revision':latest['revision'],'missing_current_source':missing_latest,'network_calls':0}

    needed={n:h for n,h in manifest['blobs'].items() if not _safe(base,n).exists()}
    originals={}; reads=0;missing_archives=[]
    # Embedded originals are already covered by the independently verified
    # continuation inventory and its outer digest. A prior CHAT's absolute
    # paths may not exist here; do not require manual extraction or a second copy.
    paths=spec['source_archives'];members=spec.get('source_archive_members')
    if members is not None and (not isinstance(members,list) or len(members)!=len(paths)
            or any(not isinstance(n,str) or n not in continuation for n in members)
            or len(set(members))!=len(members)):
        raise Conflict('BOOTSTRAP_SOURCE_MEMBER_INVALID')
    for index,path in enumerate(paths):
        if not needed.keys()-originals.keys():break
        if members is not None:
            archive=io.BytesIO(continuation[members[index]])
        elif Path(path).is_file():archive=path
        else:
            missing_archives.append(str(path));continue
        with zipfile.ZipFile(archive) as outer:
            if outer.getinfo('output.zip').file_size>4*1024*1024:raise Conflict('BOOTSTRAP_SOURCE_ARCHIVE_TOO_LARGE')
            with zipfile.ZipFile(io.BytesIO(outer.read('output.zip'))) as inner:
                if inner.getinfo('stdout.txt').file_size>8*1024*1024:raise Conflict('BOOTSTRAP_SOURCE_ARCHIVE_TOO_LARGE')
                rows=json.loads(inner.read('stdout.txt'));reads+=1
                for name in needed.keys()&rows.keys():
                    b=rows[name].encode('utf-8');blob=hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
                    if blob!=needed[name]:raise Conflict('BOOTSTRAP_SOURCE_DIGEST_MISMATCH')
                    originals[name]=b
    missing=sorted(needed.keys()-originals.keys())
    if missing:return {'kind':'AI_REQUIRED','missing_pinned_source':missing,'missing_source_archives':missing_archives,'revision':latest['revision'],'network_calls':0}
    # Fail before writes if a conflicting candidate file or pinned file exists.
    if not newer:
        for n,b in files.items():
            p=_safe(base,n)
            if p.exists() and (not p.is_file() or p.read_bytes()!=b):raise Conflict('BOOTSTRAP_EXISTING_FILE_CONFLICT')
    for n,h in manifest['blobs'].items():
        p=_safe(base,n)
        if p.exists():
            b=p.read_bytes()
            if hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()!=h:raise Conflict('BOOTSTRAP_SOURCE_DIGEST_MISMATCH')
    restored=sum(_write_missing(base,n,b) for n,b in originals.items())
    # Snapshot last: an interrupted restore is repeatable without inventing a new goal.
    count=0 if newer else sum(_write_missing(base,n,b) for n,b in files.items() if n!=snapname)
    verify_adopted_source_tree(base,manifest['blobs'])
    if not newer:_write_missing(base,snapname,snapraw)
    return {'kind':'REUSED_NEWER_ISOLATED' if newer else 'RESTORED_ISOLATED','revision':latest['revision'],'goal_identity':latest['goal_identity'],'source_restored':restored,'files_restored':count,'source_archives_read':reads,'network_calls':0,'elapsed_seconds':time.monotonic()-start}


def resume(runtime):
    """Shared normal entry: load original state and advance, never start a replacement."""
    state=runtime.status()
    return runtime.advance(state['snapshot_revision'])
