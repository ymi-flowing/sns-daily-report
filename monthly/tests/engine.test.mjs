/* Engine tests on made-up data.  Run: node --test "monthly/tests/*.test.mjs" */
import test from "node:test";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(import.meta.url);
const E = require("../engine.js");
const { buildSettings, reportWarnings } = E;
const PROPS = JSON.parse(readFileSync(new URL("../properties.json", import.meta.url), "utf8"));

const EQ = {
  "The Village": { equity: 7100000, units: 110, rate: "0.06 & 0.065", amount: 200000, days: true },
  "San Jose": { equity: 8200000, units: 120, rate: null, amount: null },
  "49th": { equity: 9300000, units: 130, rate: 0.05, amount: 100000 },
};
const EQ_HEAD = ["Name", "Equity", "Units", "Pref rate", "Pref amount", "Principal paid monthly", "Principal paid (30 days)", "Principal paid (31 days)"];
const eqBook = (at = "2026-05-01T00:00:00Z") => ({ at, workbook: { file: "eq.xlsx", sheets: [{ name: "Sheet1", hidden: false, rows: [
  [], [null, ...EQ_HEAD],
  ...Object.entries(EQ).map(([name, p]) => [null, name + " ", p.equity, p.units, p.rate, p.amount,
    p.days ? null : (p.amount ? 400 : null), p.days ? 1000 : null, p.days ? 1033 : null]),
] }] } });

const capexBook = (year = 2026, at = "2026-05-01T00:00:00Z") => ({ year, at, workbook: { file: "capex.xlsx", sheets: [
  { name: "49", hidden: false, rows: [["Total Capex"], ["1750-0030 Appliances", 999999]] },
  { name: "Summary", hidden: false, rows: [
    [null, "INVESTING ACTIVITIES"],
    [null, null, "49th", "SJ", "East"],
    [null, "1750-0030 Appliances", 1100, 2200, 3300],
    [null, "1750-0200 HVAC Replacement", 4400, 5500, 6600],
    [null, "Total", 5500, 7700, 9900],
    [null, "Project"],
    [null, "A", 70, 80, 90],
    [null, "Total Projects", 70, 80, 90],
    [null, "Total Capex", 5570, 7780, 9990],
  ] },
] } });

function stateFor(code, month = "2026-09", over = {}) {
  const p = PROPS.find(x => x.code === code);
  return {
    mode: "draft", month, warnings: [], notes: {}, capexHistory: {}, eq: eqBook(), capex: capexBook(),
    property: { code, name: p.name, region: p.region, eqName: p.eq_name, capexColumn: p.capex_column },
    settings: { typed: {}, principal: {}, projections: { ops: {}, inv: {} }, leasing: { months: {}, prior: null, budget: null }, combineRent: true },
    ...over,
  };
}
const typed = (state, values) => { state.settings.typed = values; return state; };
const at = value => ({ value, at: "2026-06-01T00:00:00Z" });

test("San Jose gets its own equity row, not The Village", () => {
  const S = buildSettings(stateFor("SJ"));
  assert.equal(S.equity, EQ["San Jose"].equity);
  assert.equal(S.units, EQ["San Jose"].units);
  assert.deepEqual(S.prefRates, []);
});

test("Eastpointe uses The Village row with both pref rates", () => {
  const S = buildSettings(stateFor("EAST"));
  assert.equal(S.equity, EQ["The Village"].equity);
  assert.deepEqual(S.prefRates, [0.06, 0.065]);
  assert.equal(S.prefBasis, "actual/360");
  assert.equal(E.prefFor(S, "2026-09"), 200000 * 0.125 * 30 / 360);
});

test("rows and columns match whole names only, ignoring case and outer spaces", () => {
  const state = stateFor("EAST");
  state.property.eqName = "  the village ";
  state.property.capexColumn = " EAST ";
  const S = buildSettings(state);
  assert.equal(S.equity, EQ["The Village"].equity);
  assert.deepEqual(S.capexBudget, { "1750-0030": 3300, "1750-0200": 6600 });
  state.property.eqName = "Village";
  state.property.capexColumn = "Eas";
  assert.equal(buildSettings(state).equity, 0);
  assert.deepEqual(buildSettings(state).capexBudget, {});
  assert.deepEqual(reportWarnings(state), ["This property is not in the EQ file", "This property has no column in the 2026 CapEx budget file"]);
});

test("the budget comes from the Summary tab, with projects and account names", () => {
  const S = buildSettings(stateFor("49thStr"));
  assert.deepEqual(S.capexBudget, { "1750-0030": 1100, "1750-0200": 4400 });
  assert.deepEqual(S.capexProjects, { A: 70 });
  assert.equal(S.capexNames["1750-0200"], "HVAC Replacement");
});

test("the budget file's account names come along even without a column", () => {
  const S = buildSettings(stateFor("TV"));
  assert.deepEqual(S.capexBudget, {});
  assert.deepEqual(Object.keys(S.capexNames), ["1750-0030", "1750-0200"]);
});

test("typed value wins over an older file", () => {
  const S = buildSettings(typed(stateFor("49thStr"), {
    equity: at(1), units: at(2), prefRates: at([0.07]), prefAmount: at(3), prefBasis: at("actual/360"),
    capexBudget: { 2026: at({ "1750-0030": 12 }) },
  }));
  assert.deepEqual([S.equity, S.units, S.prefRates, S.prefRate, S.prefAmount, S.prefBasis], [1, 2, [0.07], 0.07, 3, "actual/360"]);
  assert.deepEqual(S.capexBudget, { "1750-0030": 12 });
  assert.deepEqual(S.capexProjects, { A: 70 });
});

test("newer file wins over a typed value", () => {
  const state = typed(stateFor("49thStr"), { equity: at(1), capexBudget: { 2026: at({ "1750-0030": 12 }) } });
  state.eq = eqBook("2026-07-01T00:00:00Z");
  state.capex = capexBook(2026, "2026-07-01T00:00:00Z");
  const S = buildSettings(state);
  assert.equal(S.equity, EQ["49th"].equity);
  assert.deepEqual(S.capexBudget, { "1750-0030": 1100, "1750-0200": 4400 });
});

test("dates are compared as dates, not as text", () => {
  const state = typed(stateFor("49thStr"), { equity: { value: 1, at: "2026-05-01T00:00:00.500Z" } });
  assert.equal(buildSettings(state).equity, 1);
});

test("typed value counts when there is no file or no row, however old", () => {
  const values = { equity: { value: 5, at: "2000-01-01T00:00:00Z" }, units: { value: 6, at: "2000-01-01T00:00:00Z" },
    capexBudget: { 2026: { value: { "1750-0030": 7 }, at: "2000-01-01T00:00:00Z" } } };
  const noFile = typed(stateFor("49thStr", "2026-09", { eq: null, capex: null }), values);
  const noRow = typed(stateFor("TV"), values);
  for (const state of [noFile, noRow]) {
    const S = buildSettings(state);
    assert.equal(S.equity, 5);
    assert.equal(S.units, 6);
    assert.deepEqual(S.capexBudget, { "1750-0030": 7 });
    assert.deepEqual(reportWarnings(state), []);
  }
});

test("no budget for the year", () => {
  const jan = stateFor("49thStr", "2027-01");
  assert.deepEqual(buildSettings(jan).capexBudget, {});
  assert.equal(buildSettings(jan).capexProjects, undefined);
  assert.deepEqual(reportWarnings(jan), ["No 2027 budget"]);
  jan.settings.typed = { capexBudget: { 2027: at({ "1750-0030": 9 }) } };
  assert.deepEqual(buildSettings(jan).capexBudget, { "1750-0030": 9 });
  assert.deepEqual(reportWarnings(jan), []);
});

test("an empty typed budget counts as not typed", () => {
  const empty = { capexBudget: { 2026: at({}), 2027: at({}) } };
  const state = typed(stateFor("49thStr"), empty);
  assert.deepEqual(buildSettings(state).capexBudget, { "1750-0030": 1100, "1750-0200": 4400 });
  assert.deepEqual(reportWarnings(state), []);
  assert.deepEqual(reportWarnings(typed(stateFor("49thStr", "2027-01"), empty)), ["No 2027 budget"]);
  assert.deepEqual(reportWarnings(typed(stateFor("TV"), empty)),
    ["This property is not in the EQ file", "This property has no column in the 2026 CapEx budget file"]);
});

test("saved warnings come first", () => {
  const state = stateFor("TV", "2026-09", { warnings: ["Saved earlier"], capex: null });
  assert.deepEqual(reportWarnings(state), ["Saved earlier", "No 2026 budget", "This property is not in the EQ file"]);
});

test("the settings carry everything else in the state", () => {
  const state = stateFor("49thStr", "2026-09", { notes: { "6500-0180": "Painted" }, capexHistory: { "2026-08": { "1750-0030": 10 } } });
  Object.assign(state.settings, { principal: { "2026-09": 5 }, projections: { ops: { "2026-09": { ni: 1 } }, inv: {} },
    leasing: { months: { "2026-09": { prospects: 4 } }, prior: 0.5, budget: 0.6 }, combineRent: false });
  const S = buildSettings(state);
  assert.deepEqual(S.notes, { "2026-09": { "6500-0180": "Painted" } });
  assert.deepEqual(S.cfHistory, state.capexHistory);
  assert.deepEqual(S.principal, state.settings.principal);
  assert.deepEqual(S.projections, state.settings.projections);
  assert.deepEqual(S.leasing, state.settings.leasing);
  assert.equal(S.combineRent, false);
  S.principal["2026-09"] = 99;
  assert.equal(state.settings.principal["2026-09"], 5, "the settings are a copy, not the state itself");
});

test("an empty settings block still gives usable settings", () => {
  const S = buildSettings(stateFor("49thStr", "2026-09", { settings: {}, notes: {} }));
  assert.equal(S.combineRent, true);
  assert.deepEqual(S.principal, {});
  assert.deepEqual(S.projections, { ops: {}, inv: {} });
});

/* A T12 parsed from made-up rows: 12 months ending `last`, each amount times the month number. */
function t12Rows(last, amounts) {
  const [y, m] = last.split("-").map(Number);
  const heads = Array.from({ length: 12 }, (_, i) => {
    const k = y * 12 + (m - 1) - 11 + i;
    return `${E.MON[k % 12]} ${Math.floor(k / 12)} Actual`;
  });
  return [["Sample Gardens"], [], ["Trailing Profit And Loss Detail"], [""], [], ["Account", ...heads, "Adjusted Total"],
    ...Object.entries(amounts).map(([label, v]) => [label, ...heads.map((_, i) => v * (i + 1)), v * 78])];
}
const AMOUNTS = { "4100-9999 Total Rental Income": 1000, "4200-0010 Vacancy Loss": -50, "TOTAL INCOME": 900, "TOTAL EXPENSE": 400,
  "NET OPERATING INCOME": 500, "TOTAL NON-OPERATING EXPENSE": 100, "NET INCOME": 400 };
const CFS_ROWS = [["Sample Gardens"], [], ["Cash Flow Statement"], ["January 2027"], [], ["Account", "January 2027", "Year To Date"],
  ["INVESTING ACTIVITIES"], ["1750-0030 Appliances", -20, -20], ["TOTAL INVESTING ACTIVITIES", -20, -20]];

test("January year to date equals the month", () => {
  const state = stateFor("49thStr", "2027-01");
  const S = buildSettings(state);
  const T = E.t12Calc(E.parseT12(t12Rows("2027-01", AMOUNTS)), S);
  const bv = { period: "January 2027", lines: [] };
  const C = E.cfsCapex(E.parseCFS(CFS_ROWS), S, "2027-01");
  const R = E.returnsCalc(T, E.bvCalc(bv, S), C, S, bv);
  assert.equal(C.total.ytd, C.total.thisMonth);
  assert.equal(R.ytdA.inc, T.row("TOTAL INCOME").at(-1));
  assert.equal(R.ytdA.cf, R.rows[1].a.m);
});

test("CapEx by month includes months from history", () => {
  const S = buildSettings(stateFor("49thStr", "2026-09", { capexHistory: { "2026-07": { "1750-0030": 10, "1750-0200": 1 }, "2025-07": { "1750-0030": 500 } } }));
  const C = E.cfsCapex(E.parseCFS(CFS_ROWS), S, "2026-09");
  assert.deepEqual(C.total.months, [null, null, null, null, null, null, 11, null, 20]);
  assert.equal(C.known, 2);
});

function nonFinite(value, path = "", found = []) {
  if (typeof value === "number" && !Number.isFinite(value)) found.push(path);
  else if (value && typeof value === "object") for (const [k, v] of Object.entries(value)) nonFinite(v, `${path}.${k}`, found);
  return found;
}

test("zero rental income gives null ratios, not NaN", () => {
  const S = buildSettings(stateFor("TV", "2026-09", { capex: null }));
  const zero = Object.fromEntries(Object.keys(AMOUNTS).map(k => [k, 0]));
  const T = E.t12Calc(E.parseT12(t12Rows("2026-09", zero)), S);
  const bv = { period: "September 2026", lines: [] };
  const B = E.bvCalc(bv, S), C = E.cfsCapex({ lines: [] }, S, "2026-09");
  const R = E.returnsCalc(T, B, C, S, bv), D = E.dqCalc({ residents: [], footer: null }, 0);
  assert.equal(T.byMonth.at(-1).vacancy, null);
  assert.equal(T.byMonth.at(-1).occupancy, null);
  assert.equal(T.t12.opex, null);
  assert.equal(B.occupancy, null);
  assert.equal(C.total.pctY, null);
  assert.equal(D.pctRent, null);
  assert.equal(D.avg, null);
  assert.deepEqual(nonFinite({ T, B, C, R, D }), []);
});

const bvRows = (heads) => {
  const block = [800, 1000, -200], noBudget = [50, 0, 50], nothing = [0, 0, 0], expense = [90, -100, 190];
  const row = (label, v, ytd) => [label, ...v, ...(heads.length === 4 ? [9.9] : [null]), null, ...ytd, ...(heads.length === 4 ? [8.8] : [])];
  return [["Sample Gardens"], [], ["Budget Variance"], ["September 2026"], [], [null, "September 2026"],
    ["Account", ...heads, ...(heads.length === 4 ? [] : [null]), null, ...heads],
    row("4100-0010 Gross Potential Rent", block, noBudget),
    row("4200-0010 Vacancy Loss", nothing, expense)];
};

test("Budget Variance without Var % columns: it is calculated as ResMan does", () => {
  const [rent, vacancy] = E.parseBV(bvRows(["Actual", "Budget", "Variance"])).lines;
  assert.deepEqual(rent.month, { actual: 800, budget: 1000, variance: -200, var_pct: -0.2 });
  assert.deepEqual(rent.ytd, { actual: 50, budget: 0, variance: 50, var_pct: 1 });
  assert.equal(vacancy.month.var_pct, 0);
  assert.equal(vacancy.ytd.var_pct, 1.9);
});

test("Budget Variance with Var % columns: they are read from the file", () => {
  const [rent] = E.parseBV(bvRows(["Actual", "Budget", "Variance", "Var %"])).lines;
  assert.equal(rent.month.var_pct, 9.9);
  assert.equal(rent.ytd.var_pct, 8.8);
});

const dqRows = body => [["Sample Gardens"], [], ["Delinquency"], ["September 2026"], [], 
  ["Unit", "Residents", "Phone", "Status", "Net Change", "Previous Balance", "Total"], ...body];

test("Delinquency: a heading row inside the table is not a resident", () => {
  const d = E.parseDQ(dqRows([["Lease"], ["A1", "Example Resident", null, "Current", 5, 0, 5], ["Lease", null, "", null], [1, null, null, null, 5, 0, 5]]));
  assert.deepEqual(d.residents.map(r => r.unit), ["A1"]);
  assert.equal(E.dqCalc(d, 100).ok, true);
});

test("Delinquency: a resident without a name is kept when there is a status or an amount", () => {
  const d = E.parseDQ(dqRows([["A1", null, null, "Former"], ["A2", null, null, null, null, null, 7], ["A3", null, null, null, 0]]));
  assert.deepEqual(d.residents.map(r => r.unit), ["A1", "A2", "A3"]);
});

test("embedded workbooks get their dates back", () => {
  const wb = E.wbFromEmbedded({ file: "f", sheets: [{ name: "s", rows: [[{ __date: "2026-09-15" }]] }] });
  assert.equal(wb.sheets[0].cell("A1").getDate(), 15);
});
