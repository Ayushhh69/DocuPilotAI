"""Tenant-scoped artifact storage; callers supply server-generated identifiers only."""
import hashlib
import os
import uuid
from pathlib import Path

class StorageError(RuntimeError):pass

def selected_backend():
    backend=os.environ.get('OBJECT_STORAGE','local')
    if backend not in ('local','s3'):raise StorageError('Unknown object storage backend')
    return backend

class ArtifactStore:
    def __init__(self,workspace:Path):
        self.workspace=Path(workspace)
        try:uuid.UUID(self.workspace.name)
        except ValueError:raise StorageError('Invalid workspace storage scope') from None

    def key(self,name):
        parts=name.split('.')
        try:uuid.UUID(parts[0])
        except ValueError:raise StorageError('Invalid artifact identifier') from None
        if len(parts)>2 or (len(parts)==2 and parts[1] not in ('csv','xlsx','zip')):raise StorageError('Invalid artifact extension')
        prefix='exports' if len(parts)==2 else 'originals'
        return f'workspaces/{self.workspace.name}/{prefix}/{name}'

    def client(self,health=False):
        import boto3
        from botocore.config import Config
        if not os.environ.get('S3_BUCKET'):raise StorageError('Object storage bucket is not configured')
        return boto3.client('s3',endpoint_url=os.environ.get('S3_ENDPOINT_URL') or None,region_name=os.environ.get('AWS_DEFAULT_REGION','us-east-1'),config=Config(signature_version='s3v4',connect_timeout=1 if health else 5,read_timeout=1 if health else 15,retries={'max_attempts':0 if health else 2},s3={'addressing_style':os.environ.get('S3_ADDRESSING_STYLE','auto')}))

    def put(self,name,content,mime,backend=None):
        backend=backend or selected_backend()
        key=self.key(name)
        if backend=='local':
            self.workspace.mkdir(parents=True,exist_ok=True)
            target=self.workspace/name
            temporary=target.with_name(target.name+'.uploading-'+uuid.uuid4().hex)
            try:temporary.write_bytes(content);temporary.replace(target)
            finally:
                if temporary.exists():temporary.unlink()
            return backend
        if backend!='s3':raise StorageError('Unknown object storage backend')
        if not os.environ.get('S3_BUCKET'):raise StorageError('Object storage bucket is not configured')
        options={'Bucket':os.environ['S3_BUCKET'],'Key':key,'Body':content,'ContentType':mime,'Metadata':{'sha256':hashlib.sha256(content).hexdigest()}}
        if os.environ.get('S3_SERVER_SIDE_ENCRYPTION'):options['ServerSideEncryption']=os.environ['S3_SERVER_SIDE_ENCRYPTION']
        try:self.client().put_object(**options)
        except Exception:raise StorageError('Document storage is temporarily unavailable') from None
        return backend

    def delete(self,name,backend='local'):
        key=self.key(name)
        if backend=='local':
            try:(self.workspace/name).unlink(missing_ok=True)
            except OSError:raise StorageError('Stored file could not be deleted. Try again.') from None
            return
        if backend!='s3':raise StorageError('Unknown object storage backend')
        try:self.client().delete_object(Bucket=os.environ['S3_BUCKET'],Key=key)
        except Exception:raise StorageError('Document storage is temporarily unavailable') from None

    def read(self,name,backend='local'):
        key=self.key(name)
        if backend=='local':
            try:
                with (self.workspace/name).open('rb') as source:
                    if os.fstat(source.fileno()).st_size>32*1024*1024:raise StorageError('Stored file exceeds the download limit')
                    content=source.read(32*1024*1024+1)
                if len(content)>32*1024*1024:raise StorageError('Stored file exceeds the download limit')
                return content
            except OSError:raise StorageError('Stored file is unavailable') from None
        if backend!='s3':raise StorageError('Unknown object storage backend')
        try:
            response=self.client().get_object(Bucket=os.environ['S3_BUCKET'],Key=key)
            body=response['Body']
            try:
                if response.get('ContentLength',0)>32*1024*1024:raise StorageError('Stored file exceeds the download limit')
                content=body.read(32*1024*1024+1)
            finally:body.close()
            if len(content)>32*1024*1024:raise StorageError('Stored file exceeds the download limit')
            checksum=response.get('Metadata',{}).get('sha256')
            if checksum and checksum!=hashlib.sha256(content).hexdigest():raise StorageError('Stored file failed its integrity check')
            return content
        except StorageError:raise
        except Exception:raise StorageError('Document storage is temporarily unavailable') from None

def ready():
    if selected_backend()=='local':return True
    try:
        ArtifactStore(Path('0'*32)).client(health=True).head_bucket(Bucket=os.environ['S3_BUCKET'])
        return True
    except Exception:return False
