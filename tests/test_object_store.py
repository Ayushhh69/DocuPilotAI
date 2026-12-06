import io
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch,MagicMock
from apps.api.object_store import ArtifactStore,StorageError

class ObjectStoreTests(unittest.TestCase):
    def test_local_artifacts_and_invalid_keys(self):
        with tempfile.TemporaryDirectory() as temporary:
            path=Path(temporary)/uuid.uuid4().hex;path.mkdir()
            store=ArtifactStore(path);name=str(uuid.uuid4())
            self.assertEqual(store.put(name,b'invoice','application/pdf',backend='local'),'local')
            self.assertEqual(store.read(name),'invoice'.encode())
            for invalid in ('../secret','invoice.pdf',name+'.csv.exe'):
                with self.assertRaises(StorageError):store.read(invalid)

    def test_s3_scope_and_integrity_validation(self):
        tenant=uuid.uuid4().hex;store=ArtifactStore(Path(tenant));name=str(uuid.uuid4())
        client=MagicMock()
        with patch.dict(os.environ,{'S3_BUCKET':'private'}),patch.object(store,'client',return_value=client):
            store.put(name,b'invoice','application/pdf',backend='s3')
            call=client.put_object.call_args.kwargs
            self.assertEqual(call['Key'],f'workspaces/{tenant}/originals/{name}')
            self.assertNotIn('ACL',call)
            client.get_object.return_value={'Body':io.BytesIO(b'changed'),'Metadata':{'sha256':'bad'},'ContentLength':7}
            with self.assertRaises(StorageError):store.read(name,'s3')

    def test_missing_bucket_is_reported(self):
        store=ArtifactStore(Path(uuid.uuid4().hex))
        with patch.dict(os.environ,{'S3_BUCKET':''}):
            with self.assertRaises(StorageError):store.put(str(uuid.uuid4()),b'test','text/plain',backend='s3')

    def test_delete_is_idempotent_and_scoped(self):
        with tempfile.TemporaryDirectory() as temporary:
            path=Path(temporary)/uuid.uuid4().hex;path.mkdir()
            store=ArtifactStore(path);name=str(uuid.uuid4())
            store.put(name,b'invoice','application/pdf',backend='local')
            store.delete(name);store.delete(name)
            self.assertFalse((path/name).exists())
            with self.assertRaises(StorageError):store.delete('../secret')
            client=MagicMock()
            with patch.dict(os.environ,{'S3_BUCKET':'private'}),patch.object(store,'client',return_value=client):
                store.delete(name,'s3')
                client.delete_object.assert_called_once_with(Bucket='private',Key=f'workspaces/{path.name}/originals/{name}')
                client.delete_object.side_effect=RuntimeError('provider details')
                with self.assertRaisesRegex(StorageError,'temporarily unavailable'):store.delete(name,'s3')

if __name__=='__main__':unittest.main()
