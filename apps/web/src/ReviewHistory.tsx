import {useEffect, useState} from 'react';

type Revision = {
  id: number;
  created: string;
  fields: {key: string; before: string; after: string}[];
  line_items: {before: number; after: number} | null;
  receipt_confirmation: boolean | null;
};
type RevisionPage = {items: Revision[]; next_before: number | null};

export default function ReviewHistory({endpoint}: {endpoint: string}) {
  const [open, setOpen] = useState(false);
  const [cursor, setCursor] = useState<number | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [items, setItems] = useState<Revision[]>([]);
  const [next, setNext] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setLoading(true);
    setError(false);
    fetch(`${endpoint}/revisions/summary${cursor === null ? '' : `?before=${cursor}`}`, {signal: controller.signal})
      .then(response => {
        if (!response.ok) throw new Error('History unavailable');
        return response.json() as Promise<RevisionPage>;
      })
      .then(page => {
        if (controller.signal.aborted) return;
        setItems(previous => cursor === null ? page.items : [
          ...previous, ...page.items.filter(item => !previous.some(entry => entry.id === item.id)),
        ]);
        setNext(page.next_before);
      })
      .catch(() => { if (!controller.signal.aborted) setError(true); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [endpoint, open, cursor, attempt]);

  return <details className="revision-history" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>View saved changes</summary>
    {open && <>
      <ol>{items.map(item => <li key={item.id}>
        <time dateTime={item.created}>{new Date(item.created).toLocaleString()}</time>
        <ul>
          {item.fields.map(field => <li key={field.key}>
            <strong>{field.key.replaceAll('_', ' ')}</strong>
            <span>Before: {field.before || 'Blank'}</span>
            <span>After: {field.after || 'Blank'}</span>
          </li>)}
          {item.line_items && <li>{item.line_items.before === item.line_items.after
            ? 'Line items edited'
            : `Line items: ${item.line_items.before} before, ${item.line_items.after} after`}</li>}
          {item.receipt_confirmation !== null && <li>{item.receipt_confirmation
            ? 'Confirmed receipt has no printed number' : 'Removed receipt number confirmation'}</li>}
          {!item.fields.length && !item.line_items && item.receipt_confirmation === null && <li>No field or line-item changes</li>}
        </ul>
      </li>)}</ol>
      {loading && <p role="status">Loading review history…</p>}
      {error && <p role="alert">Couldn’t load changes. <button type="button" className="text-button" onClick={() => setAttempt(value => value + 1)}>Try again</button></p>}
      {!error && !loading && next !== null && <button type="button" className="text-button" onClick={() => setCursor(next)}>Load older changes</button>}
      {!error && !loading && !items.length && <p>No saved changes yet.</p>}
    </>}
  </details>;
}
