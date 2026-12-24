"""Nothing the first version of the page showed may be lost.

The same files go into the first version (fixtures/old_template.html, engine included) and into today's
page. On each tab every group is opened and every number that can be seen is collected. Two differences
between the engines are wanted, and the sample files leave them out instead of the comparison ignoring them:
  - ResMan's one-cell "Lease" row in the Delinquency, which the old engine counted as a resident:
    these files have no such row (test_report_page.py covers it);
  - Var %, which today's engine calculates when the export has no such column: these files have the column.
The scales beside the old charts are not data and are left out; every bar, point and value label counts.
"""
import re
import unittest
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from .base import TABS, BrowserTest, built, samples, temp_folder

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
# One line of figures per account: the first table that lists it. Text columns (notes, names) are left out later.
ROWS = """(root,codeClass)=>{ const out={}; for(const tr of root.querySelectorAll("tbody tr")){ const code=tr.querySelector("."+codeClass);
  if(code)out[code.textContent.trim()]??=[...tr.cells].slice(1).map(c=>c.innerText.trim()); } return out; }"""


def numbers(text):
    """Every number, ignoring $, commas, parentheses and signs, in whole units.
    "Sep 2026" and "Sep 26" are the same month. The digits of a name such as T12 or Q3, and the one
    formula the old page wrote out ("1 − vacancy loss ÷ ..."), are not figures."""
    text = re.sub(r"\b([A-Z][a-z]{2,8}) (?:20)?(\d\d)\b", r"\1 \2", text.replace(",", "").replace("1 − vacancy loss", ""))
    found = re.findall(r"(?<![A-Za-z\d.])\d+(?:\.\d+)?", text)
    return {int(Decimal(n).quantize(Decimal(1), ROUND_HALF_UP)) for n in found}


class ParityTest(BrowserTest):
    @classmethod
    def setUpClass(cls):
        tmp = temp_folder(cls)
        files = samples.make_reports(tmp / "in", "49th St Apartments")
        more = [samples.cash_flow(tmp / "in" / "cfs-july.xlsx", "49th St Apartments", "2026-07", 0.5),
                samples.cash_flow(tmp / "in" / "cfs-august.xlsx", "49th St Apartments", "2026-08", 0.8),
                samples.equity(tmp / "in" / "eq.xlsx", "49th"), samples.capex(tmp / "in" / "capex.xlsx", "49th"),
                samples.leasing(tmp / "in" / "leasing.xlsx")]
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

    def test_every_account_line_has_the_same_figures(self):
        """The same check line by line, so that a figure cannot count because it stands somewhere else."""
        old, new = self.open_old(), self.open_served(self.new)
        for tab in ("t12", "bva", "cash"):
            with self.subTest(tab=tab):
                old.click(f'.tab[data-tab="{OLD_TABS[tab]}"]')
                self.go(new, tab)
                self.open_groups(new)
                before = old.locator("#view .tbl-wrap").first.evaluate(ROWS, "code")
                after = new.locator("#view").evaluate(ROWS, "code")
                self.assertGreater(len(before), 5)
                for code, cells in before.items():
                    left = [sorted(numbers(c)) for c in cells if re.fullmatch(r"[\d,.()%–—−-]+", c)]
                    right = [sorted(numbers(c)) for c in after[code] if re.fullmatch(r"[\d,.()%–—−-]+", c)]
                    self.assertEqual([n for n in left if n], [n for n in right if n], code)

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
                    self.assertEqual(cell.inner_text().strip(), note["short"])
                    cell.locator("button").click()
                    lines = new.locator("#side tbody tr").evaluate_all(
                        "rows=>rows.map(tr=>[...tr.cells].map(c=>c.textContent.trim()).filter(Boolean).join(' '))")
                    self.assertEqual(lines, note["lines"])
                    new.keyboard.press("Escape")


if __name__ == "__main__":
    unittest.main()
