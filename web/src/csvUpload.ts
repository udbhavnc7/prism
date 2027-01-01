import type { CsvSeparator } from "./types";

export const CSV_SEPARATORS: ReadonlyArray<{ value: CsvSeparator; label: string }> = [
  { value: ",", label: "Comma (,)" },
  { value: ";", label: "Semicolon (;)" },
  { value: "\t", label: "Tab" },
  { value: "|", label: "Pipe (|)" },
];

export function isCsvFile(filename: string): boolean {
  return filename.toLowerCase().endsWith(".csv");
}

export function csvSeparatorLabel(separator: CsvSeparator | null | undefined): string | undefined {
  return CSV_SEPARATORS.find((choice) => choice.value === separator)?.label;
}

export function datasetUploadForm(file: File, datasetId?: string, separator?: CsvSeparator): FormData {
  const form = new FormData();
  form.append("file", file);
  if (datasetId) form.append("dataset_id", datasetId);
  if (separator !== undefined && isCsvFile(file.name)) form.append("separator", separator);
  return form;
}
