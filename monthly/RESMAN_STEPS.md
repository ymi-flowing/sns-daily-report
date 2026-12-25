# Getting the monthly reports from ResMan

What `download_reports.py` does, for whoever has to fix it or do it by hand. One saved report batch,
named **Monthly Reports**, makes all five reports for one property and one month.

Use a window at least 1440 x 1000. Below about 1100 px wide ResMan hides its menus and the form.

## 1. Sign in

Open `https://sns.myresman.com`. It sends you to `sns.auth.myresman.com`: fill `Username` and
`Password`, press **Sign in**. You are in when the address is on `sns.myresman.com` and holds `/#/`.

The login is shared and repeated tries could lock it, so the program tries **once**. A wrong password
or a request for a code stops the run.

## 2. Open the batch

On `#/Reports`, pick **Monthly Reports** in the **Report Batch** list (`#ReportBatchID`) and press the
run button (`#RunButton`). That opens the run page, form `#ReportBatchForm`.

## 3. Fill in the form

The page remembers what was picked last time, so set everything every time.

The lists are not ordinary dropdowns: typing does not filter. Press the arrow button
(`#<list id>InputButton`), click the item, then check that the list shows it.

In this order:

1. **Property** (`#PropertyOrGroupID`): the property's exact name. The list also holds groups.
   Choosing another property makes the page ask for that property's periods
   (`/Reports/GetDisplayablePropertyAccountingPeriods`). Wait for the answer: it refills the period
   list and can reset the month.
2. Tick both **Use for all** boxes (`#AccountingPeriodUseForAll`, `#DateRangeUseForAll`).
3. **Accounting period** (`#AccountingPeriodID`): the report month. This copies it into the dates and
   into every report.
4. Look at the dates and at every report's period. Set any that did not follow.
5. **Delinquency** row, its own period: the month you are in today (New York time). Delinquency is a
   picture of today, not of the report month. Set it last, so the copy does not overwrite it.
6. Leave these three unticked: `#ExportOnSeparateExcelTabs`, `#AddTimeStampToReportFileName`,
   `#ExcelExportWithTransactionDetail`. Leave **From** and **Send to** as they are.

## 4. Check before OK

Read everything back: the form's own **Report Batch** (`#ReportBatchID`), property, period, start and
end date (first and last day of the month), the three boxes, and for every report row (found by its
name, not by its position):

| Report | Type | Periods |
|---|---|---|
| Budget Variance | Period | one: the report month |
| Cash Flow Statement | Period Range | two: both the report month |
| Trailing Profit and Loss | Period | two: both the report month |
| Delinquency | Period | one: this month |
| General Ledger By Property | Period Range | two: both the report month |

The fields have ids ending `ReportBatchCustomParameters_<number>__AccountingPeriodID`,
`...__AccountingPeriodTwoID` and `...__Type`. For Budget Variance and Trailing Profit and Loss a hidden
input has the same id and name as the type list, so one id finds two things.

Cash Flow Statement, General Ledger and Delinquency also send dates of their own (`...__StartDate` and
`...__EndDate`, with `StartDate2`/`EndDate2` or `StartDateInput`/`EndDateInput`). They must be the first
and last day of the report month, Delinquency's too.

If anything differs, do **not** press OK.

The program also checks the request that OK sends, field by field, and stops it in the browser if
anything differs, so ResMan never gets it.

## 5. Press OK and wait

**OK** is `#Save`. The page sends a request to `/AsyncReports/RunReportBatch` that is answered only
when the reports are ready, usually after one or two minutes. The answer holds the download link
(`/Documents/DownloadFolder?...`).

Use the link from **this** answer. A message from an earlier run may still be on the page, and the
folder name gets a number when the batch ran before on the same day, so never build or guess it.

The program waits six minutes, then tries once more from a freshly opened form.

## 6. Download

The link gives a ZIP with one Excel file per report and one PDF of all of them. Only the Excel files
are kept. Each is recognised by what is in it, not by its name. The ledger should cover all accounts.

## What a run leaves behind in ResMan

A folder in the report batch history, and an e-mail with the download link to the address set in the
batch.
