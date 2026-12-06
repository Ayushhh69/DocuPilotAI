import {useEffect, useState} from 'react';
import {Database, ExternalLink, FileText, History} from 'lucide-react';
import './record-storage.css';
import ReviewHistory from './ReviewHistory';

type StorageInfo = {
  database: string;
  original: {backend: string; key: string; filename: string; mime: string; size: number | null; sha256: string | null};
  record: {id: string; version: number; status: string; created: string; result: unknown};
  revisions: {count: number; latest: string | null};
};

const statuses: Record<string, string> = {
  queued: 'Queued', processing: 'Processing', review_required: 'Needs review',
  approved: 'Approved', processing_failed: 'Processing failed',
};

export default function RecordStorage({id, version}: {id: string; version: number}) {
  const [open, setOpen] = useState(false);
  const [info, setInfo] = useState<StorageInfo | null>(null);
  const [error, setError] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const endpoint = `/api/v1/documents/${encodeURIComponent(id)}`;

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setInfo(null);
    setError(false);
    fetch(`${endpoint}/storage`, {signal: controller.signal})
      .then(response => {
        if (!response.ok) throw new Error('Storage details are unavailable');
        return response.json();
      })
      .then(data => { if (!controller.signal.aborted) setInfo(data); })
      .catch(() => { if (!controller.signal.aborted) setError(true); });
    return () => controller.abort();
  }, [open, endpoint, version, attempt]);

  return <details className="record-storage" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary><Database size={16} aria-hidden="true"/> Record storage</summary>
    {open && <div className="record-storage-body">
      {error ? <div role="alert">Couldn’t load storage details. <button type="button" className="text-button" onClick={() => setAttempt(value => value + 1)}>Try again</button></div>
        : !info ? <p role="status">Loading stored record…</p>
        : <>
          <section>
            <h3><FileText size={15} aria-hidden="true"/> Original file</h3>
            <dl>
              <div><dt>Storage</dt><dd>{info.original.backend === 's3' ? 'S3 object storage' : 'Workspace filesystem'}</dd></div>
              <div><dt>{info.original.backend === 's3' ? 'Object key' : 'Path relative to the data folder'}</dt><dd><code>{info.original.key}</code></dd></div>
              <div><dt>Format and size</dt><dd>{info.original.mime}{info.original.size !== null && ` · ${info.original.size.toLocaleString()} bytes`}</dd></div>
              {info.original.sha256 && <div><dt>SHA-256</dt><dd><code>{info.original.sha256}</code></dd></div>}
            </dl>
            <a className="text-button" href={`${endpoint}/original`} target="_blank" rel="noreferrer">Open original <ExternalLink size={13} aria-hidden="true"/></a>
          </section>
          <section>
            <h3><Database size={15} aria-hidden="true"/> Saved document record</h3>
            <p>{info.database} stores extracted fields and saved review edits in <code>documents.result</code>.</p>
            <dl>
              <div><dt>Document ID</dt><dd><code>{info.record.id}</code></dd></div>
              <div><dt>Status</dt><dd>{statuses[info.record.status] ?? info.record.status} · Version {info.record.version}</dd></div>
              <div><dt>Uploaded</dt><dd>{new Date(info.record.created).toLocaleString()}</dd></div>
            </dl>
            {info.record.result ? <details className="stored-json">
              <summary>View saved JSON</summary>
              <pre tabIndex={0} aria-label="Saved document result">{JSON.stringify(info.record.result, null, 2)}</pre>
            </details> : <p>Extraction has yet to save a result.</p>}
          </section>
          <section>
            <h3><History size={15} aria-hidden="true"/> Review history</h3>
            <p>{info.revisions.count} saved {info.revisions.count === 1 ? 'revision' : 'revisions'}
              {info.revisions.latest && ` · Latest ${new Date(info.revisions.latest).toLocaleString()}`}</p>
            {info.revisions.count > 0 && <ReviewHistory key={version} endpoint={endpoint}/>}
          </section>
        </>}
    </div>}
  </details>;
}
