# Private object storage

Set `OBJECT_STORAGE=s3` on both API and worker to store new originals and exports in a private S3-compatible bucket. Provision the bucket separately. Supply `S3_BUCKET`, a region and optional `S3_ENDPOINT_URL`; use workload identity where supported, or provide credentials through your platform's secret store. Never put credentials in browser code or commit them to Git.

The application proxies uploads and downloads through the authenticated API. Object keys are generated from the active server-authorized workspace and opaque artifact identifiers; the browser cannot choose bucket names or storage keys. Originals use `workspaces/{workspace_id}/originals/{document_id}` and exports use `workspaces/{workspace_id}/exports/{export_id}.{format}`. The backend stores and checks SHA-256 metadata. SDK failures are translated to storage-unavailable errors without exposing endpoint, keys or credentials.

Each database record retains its original storage backend. Existing local files remain readable when the default changes. This is not an automatic migration tool. Keep S3 settings and credentials available while any S3-backed records remain, even if the default changes back to local storage.

## Deployment requirements

- Enforce private bucket access/public-access blocking at the provider. Do not share the application's server credentials with customers.
- The API identity needs object read/write/delete access scoped to the application's prefix and bucket HeadBucket access for readiness. Extraction workers need read access to originals; a shared identity needs the union of these permissions. Do not grant public ACL creation. Application deletion removes current objects, not retained historical versions.
- Use HTTPS. Production mode rejects HTTP S3 endpoints. Configure provider-side encryption, versioning and lifecycle policies according to your retention requirements. `S3_SERVER_SIDE_ENCRYPTION` can request provider-supported encryption; it is not enabled automatically for every compatible server.
- Readiness checks the configured bucket in S3 mode. A missing/unreachable bucket makes readiness return 503.
- Coordinate database backups with versioned object-store backups. The existing local snapshot command rejects remote-backed records instead of producing an incomplete backup. Off-host backup encryption/restore testing for a real provider remain deployment work.
- Uploading a blob and committing its database record are not atomic. A crash after object upload can leave an unreferenced object. Orphan cleanup and upload-intent reconciliation remain open production requirements.

## Verification

`tests/s3_smoke.py` is an opt-in test restricted to a local endpoint and a disposable bucket. It exercises a separate worker reading a remote original, preview, export/history, anonymous access rejection, cross-tenant denials, checksum corruption rejection and quota rollback on upload failure. The ordinary unit suite also checks opaque names, local compatibility, tenant prefixes and missing configuration.

The local integration test used SeaweedFS, following its [official container setup](https://github.com/seaweedfs/seaweedfs#docker). This validates the tested protocol paths, not every S3 provider or its production durability. The client uses the [AWS SDK for Python](https://docs.aws.amazon.com/boto3/latest/reference/services/s3.html).
