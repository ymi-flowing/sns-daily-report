// The script inside the delinquency sheet, run against an imitation of Google's services. All data is made up.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const CODE = readFileSync(new URL("../../apps_script/delinquency_sheet.gs", import.meta.url), "utf8");
const RESIDENTS = [["property", "unit"], ["Arbor Place Apartments", "03B2"]];
const DEL = [["Property", "Timestamp"], ["Arbor Place Apartments", "12/28/2026, 12:03 AM"]];

function sheet({ secret = "right", residentsId = 1145142014 } = {}) {
  const kept = secret ? { SHARED_SECRET: secret } : {}, logged = [];
  const tab = (name, id, rows) => ({ getName: () => name, getSheetId: () => id,
    getDataRange: () => ({ getDisplayValues: () => rows }) });
  const all = [tab("Residents (renamed)", residentsId, RESIDENTS), tab("Del", 7, DEL), tab("Private", 8, [["never sent"]])];
  const book = { getSheets: () => all, getSheetByName: name => all.find(t => t.getName() === name) ?? null, getName: () => "Book" };
  let next = 0;
  const google = vm.createContext({
    SpreadsheetApp: { getActiveSpreadsheet: () => book },
    PropertiesService: { getScriptProperties: () => ({ getProperty: k => kept[k] ?? null, setProperty: (k, v) => { kept[k] = v; } }) },
    ContentService: { MimeType: { JSON: "json" }, createTextOutput: text => ({ setMimeType: () => text }) },
    Utilities: { getUuid: () => `0000-made-up-${++next}` },
    Logger: { log: text => logged.push(text) },
  });
  vm.runInContext(CODE, google);
  const post = body => JSON.parse(google.doPost({ postData: { contents: typeof body === "string" ? body : JSON.stringify(body) } }));
  return { google, kept, logged, post };
}

test("the right secret gets the two tabs and nothing else", () => {
  assert.deepEqual(sheet().post({ secret: "right" }), { ok: true, tabs: { Residents: RESIDENTS, Del: DEL } });
});

test("anything but the right secret is refused", () => {
  for (const body of [{ secret: "wrong" }, { secret: "" }, { secret: null }, {}, [], "null", "not json", ""])
    assert.deepEqual(sheet().post(body), { ok: false, error: "refused" }, JSON.stringify(body));
});

test("before setup() has run nobody gets in, not even without a secret", () => {
  for (const body of [{}, { secret: null }, { secret: "" }, { secret: "undefined" }])
    assert.deepEqual(sheet({ secret: null }).post(body), { ok: false, error: "refused" });
});

test("a missing tab is said and nothing is sent", () => {
  assert.deepEqual(sheet({ residentsId: 1 }).post({ secret: "right" }), { ok: false, error: "tab not found" });
});

test("setup() makes a long secret once and shows it each time", () => {
  const { google, kept, logged } = sheet({ secret: null });
  google.setup();
  const made = kept.SHARED_SECRET;
  google.setup();
  assert.ok(made.length >= 24);
  assert.equal(kept.SHARED_SECRET, made);
  assert.equal(logged.length, 2);
  assert.ok(logged.every(line => line.endsWith(made)));
});

test("the script only reads", () => {
  assert.doesNotMatch(CODE, /\.(set(Value|Formula|Name)|append|insert|delete|clear|remove)/);
});
