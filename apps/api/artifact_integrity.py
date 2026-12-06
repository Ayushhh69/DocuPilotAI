"""Trusted metadata fingerprints, committed with document/export metadata."""
import hashlib
import re
from apps.api.object_store import StorageError

def record(connection,name,backend,content,created):
    connection.execute('INSERT INTO artifact_integrity(name,object_backend,sha256,size,created) VALUES(?,?,?,?,?)',(name,backend,hashlib.sha256(content).hexdigest(),len(content),created))

def read(store,name,backend,row,legacy=False):
    if row is None and not legacy:raise StorageError('Stored file integrity metadata is missing. Contact your workspace administrator.')
    content=store.read(name,backend)
    if row is not None:
        if row['object_backend']!=backend or not re.fullmatch('[a-f0-9]{64}',row['sha256']) or not isinstance(row['size'],int) or row['size']<0:raise StorageError('Stored file integrity metadata is invalid. Contact your workspace administrator.')
        if len(content)!=row['size'] or hashlib.sha256(content).hexdigest()!=row['sha256']:raise StorageError('Stored file failed its integrity check. Contact your workspace administrator.')
    # Only explicitly enrolled older artifacts may lack a checksum baseline.
    return content
