import path from "node:path";
import { fileURLToPath } from "node:url";
import { loadPlaywright } from "./adobe_rejected_dreamstime_playwright.mjs";

const UPLOADS = "https://www.dreamstime.com/upload";
const HISTORY = `${UPLOADS}/uploads-history`;
const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);

export async function openHistory(page, { existing = false, fromUploads = false, refresh = false } = {}) {
  const table = page.getByRole("table").filter({ hasText: "ORIGINAL FILENAME" });
  const navigation = { waitUntil: "domcontentloaded", timeout: 15_000 };
  try {
    if (fromUploads) {
      await page.getByRole("link", { name: "Uploads history", exact: true }).click({ timeout: 8000 });
    } else if (!existing) {
      await page.goto(HISTORY, navigation);
    } else if (refresh && await table.isVisible()) {
      await page.reload(navigation);
    }
    await table.waitFor({ timeout: 12_000 });
  } catch {
    await page.bringToFront().catch(() => {});
    const text = await page.locator("body").innerText({ timeout: 2000 }).catch(() => "");
    if (/confirm you are|not a bot|press & hold/i.test(text)) {
      throw new Error("Dreamstime needs human verification. Complete it in the opened Edge tab, then click Retry Failed.");
    }
    const currentPath = new URL(page.url()).pathname;
    throw new Error(`Dreamstime Upload History did not show its filename table (${currentPath}). In the opened Edge tab, sign in if needed and open Uploads history, then click Retry Failed.`);
  }
  return table;
}

async function readRows(table) {
  return table.getByRole("row").evaluateAll(rows => rows.flatMap(row => {
    const cells = Array.from(row.querySelectorAll("td"), cell => cell.innerText.trim());
    return cells.length === 4 ? [[cells[2], cells[3]]] : [];
  }));
}

export async function readPage(table, jump, activePage, index, currentRows) {
  const previous = JSON.stringify(currentRows);
  await jump.fill(String(index), { timeout: 3000 });
  await jump.press("Enter", { timeout: 3000 });
  for (let retry = 0; retry < 20; retry++) {
    const current = await activePage.textContent({ timeout: 3000 });
    if (current?.trim() === String(index)) {
      const rows = await readRows(table);
      if (rows.length && JSON.stringify(rows) !== previous) return rows;
    }
    await new Promise(resolve => setTimeout(resolve, 200));
  }
  throw new Error("Could not verify all pages of Dreamstime Upload History.");
}

async function main(cdp, refresh) {
  const { chromium } = await loadPlaywright();
  const browser = await chromium.connectOverCDP(cdp, { timeout: 10_000 });
  const context = browser.contexts()[0];
  const pages = context.pages();
  const matches = (page, url) => page.url().split(/[?#]/, 1)[0].replace(/\/$/, "") === url;
  const existing = pages.find(page => matches(page, HISTORY));
  const uploads = existing ? undefined : pages.find(page => matches(page, UPLOADS));
  const page = existing || uploads || await context.newPage();
  try {
    const table = await openHistory(page, { existing: Boolean(existing), fromUploads: Boolean(uploads), refresh });
    const items = new Map();
    const jump = page.locator("input.changepage");
    const activePage = page.locator(".dt-label .current");
    const count = await jump.count() ? Number(await jump.getAttribute("max") || "1") : 1;
    let rows = await readRows(table);
    if (count > 1 && (await activePage.textContent({ timeout: 3000 }))?.trim() !== "1") {
      rows = await readPage(table, jump, activePage, 1, rows);
    }
    for (let index = 1; index <= count; index++) {
      if (index > 1) rows = await readPage(table, jump, activePage, index, rows);
      for (const [name, status] of rows) {
        if (!items.has(name)) items.set(name, status);
      }
    }
    console.log(JSON.stringify(Object.fromEntries(items)));
  } finally {
    await browser.close();
  }
}

if (isMain) {
  main(process.argv[2], process.argv.includes("--refresh")).catch(error => {
    console.error(error.message);
    process.exitCode = 1;
  });
}
