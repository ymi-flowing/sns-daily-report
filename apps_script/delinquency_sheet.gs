/**
 * Delinquency dashboard: lets the website, and nobody else, read two tabs of this sheet.
 * It only reads. The secret is kept in this script's own settings, never in this file.
 *
 * To set it up, in the delinquency sheet:
 *  1. Extensions > Apps Script. Replace what is there with this file, and save.
 *  2. Choose "setup" next to Run, press Run, and allow the access it asks for.
 *     The secret appears in the execution log.
 *  3. Deploy > New deployment > Web app. Execute as: Me. Who has access: Anyone.
 *     Copy the address that ends in /exec.
 *  4. In Vercel, add DELINQUENCY_SHEET_URL (the address) and DELINQUENCY_SHEET_SECRET (the secret),
 *     then redeploy.
 */

var RESIDENTS_TAB_ID = 1145142014; // the number after gid= in the tab's address; it survives a rename

function setup() {
  var settings = PropertiesService.getScriptProperties();
  var secret = settings.getProperty("SHARED_SECRET");
  if (!secret) {
    secret = Utilities.getUuid() + Utilities.getUuid();
    settings.setProperty("SHARED_SECRET", secret);
  }
  SpreadsheetApp.getActiveSpreadsheet().getName(); // so that Google asks for the access now
  Logger.log("DELINQUENCY_SHEET_SECRET: " + secret);
}

function doPost(e) {
  var secret = PropertiesService.getScriptProperties().getProperty("SHARED_SECRET");
  var given = null;
  try {
    given = JSON.parse(e.postData.contents).secret;
  } catch (err) {
    // not a request from the website: refused below
  }
  if (!secret || given !== secret) return answer_({ ok: false, error: "refused" });

  var book = SpreadsheetApp.getActiveSpreadsheet();
  var residents = book.getSheets().filter(function (tab) { return tab.getSheetId() === RESIDENTS_TAB_ID; })[0];
  var totals = book.getSheetByName("Del");
  if (!residents || !totals) return answer_({ ok: false, error: "tab not found" });
  return answer_({ ok: true, tabs: { Residents: cells_(residents), Del: cells_(totals) } });
}

// As shown in the sheet, so that a unit such as 03B2 and the dates arrive as they are written.
function cells_(tab) {
  return tab.getDataRange().getDisplayValues();
}

function answer_(body) {
  return ContentService.createTextOutput(JSON.stringify(body)).setMimeType(ContentService.MimeType.JSON);
}
