"""Inspect current objects for purged documents in the disposable combined stack."""
import os
from pathlib import Path
from apps.api.database import connect_workspace, workspace_ids
from apps.api.object_store import ArtifactStore
from botocore.exceptions import ClientError

if os.environ.get('DOCUPILOT_RELEASE_CHECK')!='1' or os.environ.get('S3_BUCKET')!='docupilot-release':
    raise RuntimeError('This inspection is restricted to the disposable release-check stack')

checked=0
root=Path('/app/data')
for workspace in workspace_ids(root):
    path=root/'workspaces'/workspace
    connection=connect_workspace(path)
    try:
        for doc in connection.execute("SELECT * FROM documents WHERE status='purged'").fetchall():
            assert doc['name']=='' and doc['result'] is None and doc['error'] is None
            for table in ('jobs','revisions'):
                assert not connection.execute(f'SELECT 1 FROM {table} WHERE document_id=?',(doc['id'],)).fetchone()
            assert doc['object_backend']=='s3'
            store=ArtifactStore(path)
            try:store.client().head_object(Bucket=os.environ['S3_BUCKET'],Key=store.key(doc['id']))
            except ClientError as error:assert error.response['ResponseMetadata']['HTTPStatusCode']==404
            else:raise AssertionError('Purged original still exists as a current object')
            checked+=1
    finally:connection.close()
assert checked>0,'Run the HTTP release smoke check first'
print({'purged_documents_inspected':checked,'current_originals_absent':True,'metadata_redacted':True})
