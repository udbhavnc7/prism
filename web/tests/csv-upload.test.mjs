import assert from "node:assert/strict";
import test from "node:test";
import { CSV_SEPARATORS, csvSeparatorLabel, datasetUploadForm, isCsvFile } from "../src/csvUpload.ts";

test("the four offered CSV choices use the actual separator characters", () => {
  assert.deepEqual(CSV_SEPARATORS.map(({ value }) => value), [",", ";", "\t", "|"]);
  assert.equal(csvSeparatorLabel(undefined), undefined);
  assert.equal(csvSeparatorLabel(null), undefined);
  assert.equal(csvSeparatorLabel("\t"), "Tab");
  for (const choice of CSV_SEPARATORS) assert.equal(csvSeparatorLabel(choice.value), choice.label);
});

test("CSV filenames are recognized case-insensitively without matching other extensions", () => {
  assert.equal(isCsvFile("sample.csv"), true);
  assert.equal(isCsvFile("sample.CSV"), true);
  for (const name of ["sample.tsv", "sample.csv.txt", "sample.parquet", "sample.json", "sample.xlsx"])
    assert.equal(isCsvFile(name), false);
});

for (const { value, label } of CSV_SEPARATORS) {
  test(`${label} is sent with the original file and dataset ID`, async () => {
    const bytes = new TextEncoder().encode(`name${value}value\r\n"one${value}two"${value}3\r\n`);
    const file = new File([bytes], "synthetic.CSV", { type: "text/csv" });
    const form = datasetUploadForm(file, "example-dataset", value);
    assert.equal(form.get("separator"), value);
    assert.equal(form.get("dataset_id"), "example-dataset");
    assert.equal(form.get("file").name, file.name);
    assert.deepEqual(new Uint8Array(await form.get("file").arrayBuffer()), bytes);
  });
}

test("existing callers and non-CSV imports omit separator", () => {
  const csv = new File(["name,value\none,3"], "synthetic.csv");
  assert.deepEqual([...datasetUploadForm(csv).keys()], ["file"]);
  for (const suffix of ["tsv", "txt", "xlsx", "xlsm", "parquet", "json"]) {
    const file = new File(["synthetic"], `sample.${suffix}`);
    const form = datasetUploadForm(file, "existing", ";");
    assert.deepEqual([...form.keys()], ["file", "dataset_id"]);
    assert.equal(form.get("file").name, file.name);
  }
});
