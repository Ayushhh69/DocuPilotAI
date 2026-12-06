import {act, cleanup, fireEvent, render, screen} from '@testing-library/react';
import {afterEach, expect, test, vi} from 'vitest';
import RecordStorage from '../src/RecordStorage';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

test('shows the stored result and reloads storage after a document revision', async () => {
  function response(version: number, supplier: string) {
    return new Response(JSON.stringify({
      database: 'SQLite',
      original: {backend: 'local', key: 'workspaces/demo/receipt', mime: 'image/webp', size: 12, sha256: 'abc'},
      record: {id: 'receipt', version, status: 'review_required', created: '2026-11-27T00:00:00Z', result: {supplier}},
      revisions: {count: version - 2, latest: null},
    }));
  }
  const fetchStorage = vi.fn().mockResolvedValueOnce(response(2, 'Extracted shop')).mockResolvedValueOnce(response(3, 'Reviewed shop'));
  vi.stubGlobal('fetch', fetchStorage);
  const {rerender} = render(<RecordStorage id="receipt" version={2}/>);
  expect(fetchStorage).not.toHaveBeenCalled();
  const panel = screen.getByText('Record storage').closest('details')!;
  act(() => {
    panel.open = true;
    fireEvent(panel, new Event('toggle'));
  });
  expect(await screen.findByText('Workspace filesystem')).toBeTruthy();
  expect(screen.getByText(/Extracted shop/).textContent).toContain('Extracted shop');
  rerender(<RecordStorage id="receipt" version={3}/>);
  expect(await screen.findByText(/Reviewed shop/)).toBeTruthy();
  expect(screen.getByText('1 saved revision')).toBeTruthy();
  expect(fetchStorage).toHaveBeenCalledTimes(2);
  fetchStorage.mockResolvedValueOnce(new Response(JSON.stringify({
    items: [{id: 2, created: '2026-11-27T00:00:00Z', fields: [
      {key: 'supplier_name', before: 'Extracted shop', after: 'Reviewed shop'},
    ], line_items: null, receipt_confirmation: null}],
    next_before: null,
  })));
  const history = screen.getByText('View saved changes').closest('details')!;
  act(() => {
    history.open = true;
    fireEvent(history, new Event('toggle'));
  });
  expect(await screen.findByText('Before: Extracted shop')).toBeTruthy();
  expect(screen.getByText('After: Reviewed shop')).toBeTruthy();
  expect(fetchStorage.mock.calls[2][0]).toBe('/api/v1/documents/receipt/revisions/summary');
});
