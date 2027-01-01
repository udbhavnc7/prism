import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";

import { api } from "../api";
import { CSV_SEPARATORS, isCsvFile } from "../csvUpload";
import type { CsvSeparator, DatasetVersion } from "../types";

export type DatasetUpload = (file: File, datasetId?: string) => Promise<DatasetVersion | null>;

export function useDatasetUpload() {
  const resolver = useRef<((value: CsvSeparator | null) => void) | null>(null);
  const [pendingFilename, setPendingFilename] = useState<string | null>(null);

  useEffect(() => () => {
    resolver.current?.(null);
    resolver.current = null;
  }, []);

  const uploadDataset: DatasetUpload = async (file, datasetId) => {
    if (!isCsvFile(file.name)) return api.upload(file, datasetId);
    if (resolver.current) return null;
    const separator = await new Promise<CsvSeparator | null>((resolve) => {
      resolver.current = resolve;
      setPendingFilename(file.name);
    });
    if (separator === null) return null;
    return api.upload(file, datasetId, separator);
  };

  function finish(separator: CsvSeparator | null) {
    const resolve = resolver.current;
    resolver.current = null;
    setPendingFilename(null);
    resolve?.(separator);
  }

  return { uploadDataset, pendingFilename, finish };
}

export default function CsvUploadDialog({ filename, onFinish }: {
  filename: string;
  onFinish: (separator: CsvSeparator | null) => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const [separator, setSeparator] = useState<CsvSeparator>(",");

  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);

  return (
    <dialog
      ref={dialogRef}
      className="csv-upload-dialog"
      aria-labelledby={titleId}
      onCancel={(event) => { event.preventDefault(); onFinish(null); }}
    >
      <form onSubmit={(event) => { event.preventDefault(); onFinish(separator); }}>
        <h2 id={titleId}>Import CSV</h2>
        <p className="muted break">{filename}</p>
        <label className="field">
          <span>CSV separator</span>
          <select autoFocus value={separator} onChange={(event) => setSeparator(event.target.value as CsvSeparator)}>
            {CSV_SEPARATORS.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <p className="muted small">Choose the character separating fields in this file. Quoted fields stay intact.</p>
        <div className="ask__actions">
          <button className="btn btn--primary" type="submit">Upload CSV</button>
          <button className="btn btn--ghost" type="button" onClick={() => onFinish(null)}>Cancel</button>
        </div>
      </form>
    </dialog>
  );
}
