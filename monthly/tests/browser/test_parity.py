"""Nothing the first version of the page showed may be lost or changed.

The same files go into the first version (fixtures/old_template.html, engine included) and into today's
page. Two comparisons, tab by tab with every group open:
  - every number that can be seen on the old tab is somewhere on the new one;
  - every labelled figure has the same value under its new label, with its sign and its shown decimals:
    the figure strips, each table line by line and column by column, and each chart month by month.
Two differences between the engines are wanted, and the sample files leave them out instead of the
comparison ignoring them:
  - ResMan's one-cell "Lease" row in the Delinquency, which the old engine counted as a resident:
    these files have no such row (test_report_page.py covers it);
  - Var %, which today's engine calculates when the export has no such column: these files have the column.
Also left out by the data: the rent accounts are not the largest variance, because today's page adds the two up there.
Shown differently on purpose, and compared as such: CapEx accounts are spending (positive) in today's table,
delinquency amounts are in whole dollars, and percentages in charts have a decimal more.
The scales beside the old charts are not data and are left out; every bar, point and value label counts.
"""
import re
import unittest
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from .base import TABS, BrowserTest, built, samples, temp_folder

NAME = "49th St Apartments"
OLD_TEMPLATE = Path(__file__).resolve().parents[1] / "fixtures" / "old_template.html"
OLD_TABS = dict(zip(TABS, ["summary", "t12", "budget", "cash", "dq", "charts"]))
DATA = re.compile(r'(<script id="embedded-data" type="application/json">)(.*?)(</script>)', re.S)

# The text that can be seen inside an element, one piece per line. A chart's scale has no style of its own
# and is not centred, unlike its value labels and month names.
VISIBLE = """root=>{ const out=[]; const walk=document.createTreeWalker(root,NodeFilter.SHOW_TEXT);
  while(walk.nextNode()){ const el=walk.currentNode.parentElement;
    if(el.closest("title,script,style")||!el.checkVisibility({visibilityProperty:true}))continue;
    if(el.tagName==="text"&&!el.getAttribute("style")&&!el.getAttribute("class")&&el.getAttribute("text-anchor")!=="middle")continue;
    if(walk.currentNode.nodeValue.trim())out.push(walk.currentNode.nodeValue); }
  return out.join("\\n"); }"""
# Every figure strip and table of a tab with its labels, in one shape for both pages:
# {figures: {label: [value, the rest of its text]}, tables: [{title, heads, rows: {label: [cells]}, tones: {label: [good, bad or ""]}}], points: {"month|series": value}}
READ = """root=>{ const text=el=>el?el.innerText.replace(/\\s+/g," ").trim():"", figures={}, points={};
  for(const box of root.querySelectorAll(".tile,.strip>div")){ const [label,value,...rest]=[...box.children]; figures[label.textContent.trim()]=[text(value),rest.map(text).join(" | ")]; }
  const tables=[...root.querySelectorAll("table")].filter(t=>!t.matches(".gl")).map(t=>{ const rows={}, tones={}, card=t.closest(".card,section");
    for(const tr of t.tBodies[0].rows){ if(tr.hidden||tr.matches(".sep,.none,.remark"))continue; const code=tr.querySelector(".code"), [first,...cells]=[...tr.cells]; const name=text(code)||text(first);
      if(!(name in rows)){ rows[name]=cells.map(text); tones[name]=cells.map(c=>c.matches(".good,.pos")?"good":c.matches(".bad,.neg")?"bad":""); } }
    return {title:text(card&&card.querySelector("h2")),heads:[...t.tHead?.rows??[]].at(-1)?[...[...t.tHead.rows].at(-1).cells].map(text):[],rows,tones}; });
  for(const t of root.querySelectorAll("svg title")){ const m=t.textContent.match(/^(.+?) · (.+): (.+)$/); if(m)points[m[1]+"|"+m[2]]=m[3]; }
  for(const hit of root.querySelectorAll("[data-tip]")){ const [month,...lines]=hit.dataset.tip.split("\\n"); for(const l of lines){ const m=l.match(/^(.*?) ([−$\\d–—-].*)$/); if(m)points[month+"|"+m[1]]??=m[2]; } }
  return {figures,tables,points}; }"""

N = r"((?:[−+-]\s?)?\$?\d+(?:,\d{3})*(?:\.\d+)?%?)"
# old label: [(where in the old text, new label, where in the new text)]; None is the large value itself
FIGURES = {
    "summary": {
        "Economic occupancy": [(None, "Economic occupancy", None), (f"Vacancy {N}", "Economic occupancy", f"Vacancy {N}"), (f"{N} vs last month", "Economic occupancy", f"{N} from August")],
        "Net operating income": [(None, "NOI", None), (f"OpEx {N}", "NOI", f"Expenses are {N}"), (f"{N} vs budget", "NOI", f"{N} vs budget")],
        "Net income": [(None, "Net income", None), (f"{N} annualized", "Net income", f"{N} a year"), (f"{N} vs budget", "Net income", f"{N} vs budget")],
        "Annualized return on equity": [(None, "Return on equity", None), (rf"Q3\.2026: {N}", "Return on equity", rf"Q3\.2026 {N}"), (f"T12: {N}", "Return on equity", f"12 months {N}")],
        "Delinquency": [(None, "Delinquency", None), (f"{N} accounts", "Delinquency", f"{N} accounts"), (f"{N} of monthly rental income", "Delinquency", f"{N} of September rent")],
        "CapEx year to date": [(None, "CapEx this year", None), (f"Budget to date {N}", "CapEx this year", f"budget to date {N}"), (f"{N} of budget to date", "CapEx this year", f"{N} used")]},
    "t12": {
        "Q3.2026 net income": [(None, "Q3.2026 net income", None), (f"× 4 = {N}", "Q3.2026 net income", f"{N} a year"), (f"{N} return on equity", "Q3.2026 return on equity", None)],
        "Trailing 12 return on equity": [(None, "12-month return on equity", None), (f": {N}", "12-month return on equity", f"{N} by the old workbook method")],
        "Change vs last month": [(None, "Net income change", None), (f"Income {N}", "Income change", None), (f"Expense {N}", "Expense change", None)],
        "5-month averages": [(None, "Total expense", None), (f"Payroll {N}", "Payroll", None), (f"R&M {N} ·", "Maintenance & repairs", None), (f"R&M {N} per unit", "Repairs per unit", None)]},
    "bva": {
        "Economic occupancy": [(None, "Economic occupancy", None), (f"Vacancy {N}", "Economic occupancy", f"Vacancy {N}")],
        "Vacancy loss × 12 ÷ equity": [(None, "Vacancy loss", None)],
        "Loss to lease × 12 ÷ equity": [(None, "Loss to lease", None)],
        "Largest variance": [(None, "Largest variance", None)]},
    "cash": {
        "Operating cash flow": [(None, "Operating cash flow", None), (f"Net income {N}", "Operating cash flow", f"Net income {N}"), (f"YTD {N}", "Operating cash flow", f"{N} this year")],
        "CapEx this month": [(None, "CapEx", None), (f"YTD {N}", "CapEx", f"{N} this year"), (f"{N} of budget to date", "CapEx", f"{N} of budget to date")],
        "Distributions": [(None, "Distributions", None), (f"YTD {N}", "Distributions", f"{N} this year")],
        "Net cash change": [(None, "Net change in cash", None), (f"YTD {N}", "Net change in cash", f"{N} this year")],
        "Ending cash": [(None, "Ending cash", None), (f"at {N}", "Ending cash", f"{N} at the start")]},
    "del": {
        "Total delinquent": [(None, "Total owed", None), (f"{N} accounts", "Total owed", f"{N} accounts"), (f"average {N}", "Total owed", f"{N} on average")],
        "% of monthly rental income": [(None, "Total owed", f"{N} of September rent")],
        **{group: [(None, group, None)] for group in ("Current residents", "Under eviction", "Former residents")}},
}
LINES = {"TOTAL INCOME": "Total income", "TOTAL EXPENSE": "Total expense", "NET OPERATING INCOME": "NOI", "TOTAL NON-OPERATING EXPENSE": "Total non-operating",
         "NET INCOME": "Net income", "Net Income": "Net income", "TOTAL OPERATING ACTIVITIES": "Operating activities", "TOTAL INVESTING ACTIVITIES": "Investing activities",
         "TOTAL FINANCING ACTIVITIES": "Financing activities", "NET CASH INCREASE": "Net change in cash", "Beginning Cash Balance": "Beginning cash", "Ending Cash Balance": "Ending cash"}
RATIOS = {"Vacancy % of rental income": "Vacancy", "Bad debt % of rental income": "Bad debt", "OpEx % of income": "Expense ratio",
          "Annualized return on equity": "Return on equity", "Net income × 12": "Net income × 12"}
RETURNS = {"Net income": "Net income", "Net income − CapEx": "After CapEx", "Net income − CapEx − principal − pref": "After CapEx, principal and pref"}
WINDOWS = {"YTD budget": "Year to date, budget", "YTD actual": "Year to date, actual", "Q3.2026 actual": "Q3.2026, actual",
           "Q3.2026 budget cash flow (OPS)": "Q3.2026, budget", "Q3.2026 investor cash flow (INV)": "Q3.2026, investor"}
COLUMNS = {"Resident": "Resident", "Status": "Status", "Lease end": "Lease end", "Move out": "Move out", "Previous balance": "Owed before", "Net change": "Change",
           "Total": "Owed", "Times late": "Times late", "Notes": "Notes"}
SERIES = {"summary": {"NOI": "NOI", "Net income": "Net income", "Economic occupancy": "Occupancy"},
          "charts": {"Total income": "Income", "Total expense": "Expense", "NOI": "NOI", "Expense per unit / yr": "Per unit a year", "OpEx % of income": "Expense ratio",
                     "Prospects": "Prospects", "Financial occupancy": "Occupancy", "Budget occupancy": "Budget", "Vacancy loss": "Vacancy loss", "Vacancy %": "Of rental income",
                     "Renewals": "Renewed", "NTV": "Notice to vacate", "Renewal %": "Renewal rate", "Net income": "Net income", "CoC (annualized)": "Return"}}


def numbers(text):
    """Every number, ignoring $, commas, parentheses and signs, in whole units.
    "Sep 2026" and "Sep 26" are the same month. The digits of a name such as T12 or Q3, and the one
    formula the old page wrote out ("1 − vacancy loss ÷ ..."), are not figures."""
    text = re.sub(r"\b([A-Z][a-z]{2,8}) (?:20)?(\d\d)\b", r"\1 \2", text.replace(",", "").replace("1 − vacancy loss", ""))
    found = re.findall(r"(?<![A-Za-z\d.])\d+(?:\.\d+)?", text)
    return {int(whole(Decimal(n))) for n in found}


def as_now(code, short):
    """An old note, "Filing fee × 2 ($620) · Writ ($90)", the way it is written today: a line for each, and income as plus."""
    def line(part):
        m = re.fullmatch(r"(.+?)(?: × (\d+))? \((−?)(\$[\d,]+)\)", part)
        if not m:
            return part
        minus = bool(m[3]) == (code[0] in "67" or code.startswith("1750"))
        return f"{m[2] + ' x ' if m[2] else ''}{m[1]} = {'- ' if minus else ''}{m[4]}"
    lines = [line(part) for part in short.split(" · ")]
    return " ".join(x if x.startswith("+") else f"• {x}" for x in lines) if len(lines) > 1 else lines[0]


def whole(number, places=0):
    return number.quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP)


def shown(text):
    """(number with its sign, shown decimals, unit); None for "no value"; the text itself when it is not a figure."""
    text = text.strip()
    if text in ("—", "·", "no budget", "No budget"):
        return None
    if text == "–":
        return Decimal(0), 0, ""
    m = re.fullmatch(r"(\()?(?:([−+-])\s?)?\$?(\d+(?:,\d{3})*)(\.\d+)?([%KkM]?)\)?", text)
    if not m:
        return text
    number = Decimal(m[3].replace(",", "") + (m[4] or ""))
    return -number if m[1] or m[2] in ("−", "-") else number, len(m[4] or ".") - 1, m[5].upper()


class ParityTest(BrowserTest):
    maxDiff = None
    kept = None  # today's page and what read_both() found

    @classmethod
    def setUpClass(cls):
        tmp = temp_folder(cls)
        files = samples.make_reports(tmp / "in", NAME)
        more = [samples.cash_flow(tmp / "in" / "cfs-july.xlsx", NAME, "2026-07", 0.5), samples.cash_flow(tmp / "in" / "cfs-august.xlsx", NAME, "2026-08", 0.8),
                samples.equity(tmp / "in" / "eq.xlsx", "49th"), samples.capex(tmp / "in" / "capex.xlsx", "49th"), samples.leasing(tmp / "in" / "leasing.xlsx")]
        cls.new = built(tmp, [*files.values(), *more])
        payload = DATA.search(cls.new)
        cls.old = DATA.sub(lambda m: m[1] + payload[2] + m[3], OLD_TEMPLATE.read_text(encoding="utf-8"), count=1)

    def open_old(self):
        # Its libraries and web fonts are not needed here.
        page = self.new_page(self.old, blocked=("https://",))
        page.goto("http://app.test/api/monthly_report")
        page.wait_for_function("document.querySelector('#loadMsg').textContent.includes('Built')")
        return page

    def open_groups(self, page):
        for button in page.locator("[data-do=expand][aria-expanded=false]").all():
            button.click()

    def read_both(self):
        """{tab: what READ finds} of the old and of today's page, read once for all tests."""
        kept = type(self).kept
        if kept and kept[0] is self.new:
            return kept[1]
        old, new, out = self.open_old(), self.open_served(self.new), ({}, {})
        for tab in TABS:
            old.click(f'.tab[data-tab="{OLD_TABS[tab]}"]')
            self.go(new, tab)
            self.open_groups(new)
            out[0][tab], out[1][tab] = (page.locator("#view").evaluate(READ) for page in (old, new))
        type(self).kept = self.new, out
        return out

    def same(self, old, new, where, sign=1, places=None):
        """places: how many decimals today's page shows where that is fewer than before."""
        a, b = shown(old), shown(new)
        if isinstance(a, tuple):
            a = a[0] * sign, *a[1:]
            if places is not None:
                a = whole(a[0], places), places, a[2]
        self.assertEqual(a, b, where)

    def same_row(self, old, new, where, **options):
        self.assertEqual(len(old), len(new), where)
        for i, (a, b) in enumerate(zip(old, new)):
            self.same(a, b, f"{where}, column {i + 1}", **options)

    def table(self, read, title):
        found = [t for t in read["tables"] if t["title"].startswith(title)]
        self.assertTrue(found, f"no table {title}")
        return found[0]

    # ---- by presence
    def test_every_number_is_still_there(self):
        old, new = self.open_old(), self.open_served(self.new)
        for tab in TABS:
            with self.subTest(tab=tab):
                old.click(f'.tab[data-tab="{OLD_TABS[tab]}"]')
                self.go(new, tab)
                self.open_groups(new)
                before = numbers(old.locator("#view").evaluate(VISIBLE))
                after = numbers(new.locator("#view").evaluate(VISIBLE))
                self.assertGreater(len(before), 25)
                self.assertEqual(sorted(before - after), [])

    # ---- by label
    def test_the_sample_cannot_hide_a_swap(self):
        """Figures that could be mistaken for each other are different in the sample."""
        for label, amounts, budget in samples.lines():
            self.assertEqual(len({*amounts, budget}), 13, label)
        _, new = self.read_both()
        for tab in FIGURES:
            values = [v for v, _ in new[tab]["figures"].values()]
            self.assertEqual(len(set(values)), len(values), tab)
        for table, columns in (("Cash-on-cash return", 9), ("Year to date and", 6)):
            rows = [r[:columns] for r in self.table(new["bva"], table)["rows"].values()]
            for row in rows:
                filled = [c for c in row if c not in ("", "–", "—")]
                self.assertGreaterEqual(len(set(filled)), len(filled) - 1, row)  # net income equals cash flow without principal
            self.assertEqual(len({tuple(r) for r in rows}), len(rows))
        residents = [r for name, r in self.table(new["del"], "Accounts")["rows"].items() if name.isdigit()]
        self.assertGreater(sum(r[3] != r[4] for r in residents), len(residents) - 1)

    def test_every_figure_has_its_value(self):
        old, new = self.read_both()
        for tab, labels in FIGURES.items():
            before, after = old[tab]["figures"], new[tab]["figures"]
            self.assertEqual(set(before), set(labels), tab)
            for label, parts in labels.items():
                value, rest = before[label]
                rest = rest.replace("▲ ", "+").replace("▼ ", "−")
                found = []
                for where, new_label, new_where in parts:
                    with self.subTest(tab=tab, figure=label, part=where or "value"):
                        self.assertIn(new_label, after)
                        new_value, new_rest = after[new_label][0], after[new_label][1].replace(" pts", "%")
                        a = value if where is None else re.search(where, rest)[1]
                        b = new_value if new_where is None else (re.search(new_where, new_rest) or [None, "not shown"])[1]
                        found.append(a)
                        self.same(a, b, f"{tab}: {label} {where or ''}", places=0 if tab == "del" and "%" not in a else None)
                # Nothing in the old figure is left without a counterpart; 4, 11 and 12 are the multipliers in its explanation.
                left = re.findall(N, re.sub(r"Q\d\.\d{4}|T12|÷11×12|× \d+", "", rest))
                self.assertEqual(sorted(left), sorted(f for f in found if f != value or f in left), f"{tab}: {label}")
        self.assertEqual(new["bva"]["figures"]["Largest variance"][1], old["bva"]["figures"]["Largest variance"][1])
        used = self.table(new["cash"], "CapEx against budget")["rows"]["Total with projects"][4]
        self.assertIn(f"{used} of yearly budget", new["summary"]["figures"]["CapEx this year"][1])

    def new_line(self, label, rows):
        """Today's name of an old total: a name of its own, or its section's."""
        name = LINES.get(label, label)
        return name if name in rows else re.sub(r"^Total ", "", name)

    def test_every_line_of_the_t12_and_the_budget(self):
        old, new = self.read_both()
        for tab, title, columns in (("t12", "Trailing 12 months", 13), ("bva", "Budget vs. actual", 8)):
            before, after = old[tab]["tables"][0]["rows"], self.table(new[tab], title)["rows"]
            colors, new_colors = old[tab]["tables"][0]["tones"], self.table(new[tab], title)["tones"]
            ratios = self.table(new["t12"], "Ratios")["rows"]
            self.assertGreater(len(before), 35)
            for label, cells in before.items():
                if len(cells) < columns:
                    continue  # a heading
                with self.subTest(tab=tab, line=label):
                    if label in RATIOS:
                        self.assertIn(RATIOS[label], ratios)
                        self.same_row(cells[:columns], ratios[RATIOS[label]][:columns], label)
                    else:
                        name = self.new_line(label, after)
                        self.same_row(cells[:columns], after[name][:columns], label)
                        # Var % had the color of its variance and is plain now.
                        self.assertEqual([c for i, c in enumerate(colors[label][:columns]) if i not in (3, 7)],
                                         [c for i, c in enumerate(new_colors[name][:columns]) if i not in (3, 7)], label)
            for name in RATIOS if tab == "t12" else ():
                self.assertIn(name, before)

    def test_every_return(self):
        old, new = self.read_both()
        for tab in ("summary", "bva"):
            before, after = self.table(old[tab], "Cash-on-cash")["rows"], self.table(new[tab], "Cash-on-cash return")["rows"]
            for label, name in RETURNS.items():
                with self.subTest(tab=tab, line=label):
                    self.same_row(before[label], after[name], label)
        before, after = self.table(old["bva"], "Year to date and")["rows"], self.table(new["bva"], "Year to date and")["rows"]
        self.assertEqual(set(before), set(WINDOWS))
        for label, name in WINDOWS.items():
            with self.subTest(window=label):
                self.same_row([c for c in before[label] if c], [c for c in after[name] if c], label)
        # The rows with an average month: the same yearly return, and the window's cash flow divided by its months.
        averages = self.table(new["bva"], "Cash-on-cash return")["rows"]
        for name, months, sources in (("Q3.2026, average month", 3, ("Q3.2026 actual", "Q3.2026 budget cash flow (OPS)", "Q3.2026 investor cash flow (INV)")),
                                      ("Year to date, average month", 9, ("YTD actual", "YTD budget", None))):
            for block, source in enumerate(sources):
                with self.subTest(line=name, block=block):
                    month, year, rate = averages[name][3 * block:3 * block + 3]
                    if source is None:
                        self.assertEqual((month, year, rate), ("—", "—", "—"))
                        continue
                    cash, old_rate = [c for c in before[source] if c][-2:]
                    self.same(old_rate, rate, name)
                    self.assertAlmostEqual(shown(month)[0], shown(cash)[0] / months, delta=1)
                    self.assertAlmostEqual(shown(year)[0], shown(cash)[0] / months * 12, delta=12)

    def test_the_summary_against_the_old_budget_tab(self):
        """These two tables are new. Their figures are those of the old Budget vs. Actual tab."""
        old, new = self.read_both()
        before = old["bva"]["tables"][0]["rows"]
        rows = self.table(new["summary"], "Against budget")["rows"]
        self.assertEqual(list(rows), ["Total income", "Total expense", "NOI", "Total non-operating", "Net income"])
        for label, name in list(LINES.items())[:5]:
            with self.subTest(line=label):
                self.same_row([before[label][i] for i in (0, 1, 2, 4, 5, 6)], rows[name], label)
        biggest = self.table(new["summary"], "Biggest differences")["rows"]
        variances = {label: Decimal(str(round(amounts[-1] - budget, 2))) for label, amounts, budget in samples.lines()}
        self.assertEqual(len(biggest), 5)
        for name, (kind, actual, budget, effect) in biggest.items():
            with self.subTest(difference=name):
                label = next(v for v in variances if v.endswith(" " + name))
                variance = variances[label]
                if name == "Gross Potential Rent":
                    variance += variances["4100-0001 Rent"]  # today's page adds the two rent accounts up here
                else:
                    self.assertEqual(shown(before[label[:9]][2])[0], whole(variance))
                income = label[0] in "45"
                self.assertEqual((kind, re.sub(r"\s", " ", effect)), ("Income" if income else "Expense", f"{'+' if (variance > 0) == income else '-'} ${abs(whole(variance)):,}"))
                self.assertAlmostEqual(shown(actual)[0] - shown(budget)[0], variance, delta=1)

    def test_every_line_of_the_cash_flow(self):
        old, new = self.read_both()
        before = old["cash"]["tables"][0]["rows"]
        capex, statement = (self.table(new["cash"], t)["rows"] for t in ("CapEx against budget", "Cash flow statement"))
        self.assertGreater(len(before), 20)
        for label, cells in before.items():
            if len(cells) < 6:
                continue  # a heading
            with self.subTest(line=label):
                spent, budgets = cells[:2], cells[2:5]
                if label.startswith(("1750", "Budgeted project", "Total CapEx budget")) or label == "TOTAL INVESTING ACTIVITIES":
                    name = {"TOTAL INVESTING ACTIVITIES": "Total CapEx", "Total CapEx budget incl. projects": "Total with projects"}.get(label, label.replace("Budgeted project", "Project"))
                    row = capex[name]
                    for i in (0, 1):
                        if spent[i]:
                            self.same(spent[i], row[i], label, sign=-1)
                    self.same_row([b or "—" for b in budgets] if label.startswith("1750") else budgets, row[2:5], label)
                if not label.startswith(("1750", "Budgeted project", "Total CapEx budget")):
                    self.same_row(spent, statement[self.new_line(label, statement)][:2], label)
        self.same_row(["(" + c + ")" if c != "–" else c for c in capex["Total CapEx"][:2]], statement["CapEx, all accounts above"][:2], "CapEx in the statement")
        months = [self.table(read["cash"], "CapEx by month")["rows"] for read in (old, new)]
        self.assertEqual(set(months[0]), set(months[1]))
        for label, cells in months[0].items():
            self.same_row(cells, months[1][label], label)

    def test_every_resident(self):
        old, new = self.read_both()
        before, after = old["del"]["tables"][0], self.table(new["del"], "Accounts")
        self.assertEqual(set(before["heads"][1:]), set(COLUMNS))
        self.assertEqual(sum(label.isdigit() for label in before["rows"]), len(samples.RESIDENTS))
        for label, cells in before["rows"].items():
            with self.subTest(line=label):
                if label.isdigit():
                    a, b = dict(zip(before["heads"][1:], cells)), dict(zip(after["heads"][1:], after["rows"][label]))
                    for column, name in COLUMNS.items():
                        money = column in ("Previous balance", "Net change", "Total")
                        self.same(a[column], b[name], f"{label}, {column}", places=0 if money else None)
                elif len(cells) > 3:  # the totals: before, change, owed. Now: owed, before, change
                    name = "All accounts" if label.startswith("All") else label.removeprefix("Total ").capitalize()
                    amounts = next(cells for label, cells in after["rows"].items() if label.startswith(name + " "))[1:4]
                    self.same_row(cells[1:4], [amounts[1], amounts[2], amounts[0]], label, places=0)

    def test_every_month_of_the_charts(self):
        old, new = self.read_both()
        for tab, series in SERIES.items():
            before, after = old[tab]["points"], new[tab]["points"]
            self.assertEqual({p.split("|")[1] for p in before}, set(series), tab)
            for point, value in before.items():
                month, name = point.split("|")
                with self.subTest(tab=tab, month=month, series=name):
                    a, places, unit = shown(value)
                    b, more, _ = shown(after[f"{month}|{series[name]}"].removesuffix(" signed"))
                    if unit in ("K", "M") and "K" not in after[f"{month}|{series[name]}"]:
                        b /= {"K": 1000, "M": 1000000}[unit]
                    room = (Decimal(1).scaleb(-places) + Decimal(1).scaleb(-more)) / 2
                    self.assertLessEqual(abs(a - b), room, (value, b))

    def test_every_note_keeps_its_ledger_lines(self):
        old, new = self.open_old(), self.open_served(self.new)
        for tab in ("t12", "cash"):
            old.click(f'.tab[data-tab="{OLD_TABS[tab]}"]')
            self.go(new, tab)
            self.open_groups(new)
            notes = old.evaluate("""()=>[...document.querySelectorAll("#view td.note")].filter(td=>td.querySelector("table.gl")).map(td=>({
                code:td.querySelector(".note-edit").dataset.code, short:td.querySelector("summary").textContent,
                lines:[...td.querySelectorAll("table.gl tr")].map(tr=>[...tr.cells].map(c=>c.textContent.trim()).filter(Boolean).join(" "))}))""")
            self.assertGreater(len(notes), 1)
            for note in notes:
                with self.subTest(code=note["code"]):
                    cell = new.locator(f'[data-note-cell="{note["code"]}"]')
                    shown_now, before = re.sub(r"\s+", " ", cell.inner_text()).strip(), as_now(note["code"], note["short"])
                    if before.endswith(" +1 more"):  # that one is written out now
                        shown_now, before = shown_now[:len(before) - 8], before[:-8]
                    self.assertEqual(shown_now, before)
                    cell.locator("button").click()
                    lines = new.locator("#account tbody tr").evaluate_all(
                        "rows=>rows.map(tr=>[...tr.cells].map(c=>c.textContent.trim()).filter(Boolean).join(' '))")
                    # amounts look different now, and income is plus
                    plain = [re.sub(r"-\s\$([\d,.]+)$", r"(\1)", line).replace("$", "") for line in lines]
                    turned = [re.sub(r"\(([\d,.]+)\)$|([\d,.]+)$", lambda m: m[1] or f"({m[2]})", line) for line in note["lines"]]
                    self.assertEqual(plain, note["lines"] if note["code"][0] in "67" or note["code"].startswith("1750") else turned)
                    new.keyboard.press("Escape")


if __name__ == "__main__":
    unittest.main()
