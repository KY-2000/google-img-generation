import path from "node:path";
import { fileURLToPath } from "node:url";
import { loadPlaywright } from "./adobe_rejected_dreamstime_playwright.mjs";

const UPLOADS = "https://www.dreamstime.com/upload";
const HISTORY = `${UPLOADS}/uploads-history`;
const isMain = process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);

const matches = (page, url) => page.url().split(/[?#]/, 1)[0].replace(/\/$/, "") === url;

class VerificationRequired extends Error {}

async function checkVerification(page) {
  for (const frame of page.frames()) {
    const prompt = frame.getByText(/press\s*&\s*hold|confirm you are\s+a human|not a bot/i).first();
    if (!await prompt.isVisible().catch(() => false)) continue;
    if (frame !== page.mainFrame()) {
      // The widget may remain mounted in a hidden iframe after verification.
      const element = await frame.frameElement().catch(() => null);
      if (!element) continue;
      const visible = await element.isVisible().catch(() => false);
      await element.dispose();
      if (!visible) continue;
    }
    throw new VerificationRequired("Dreamstime needs human verification in Edge.");
  }
}

export async function openHistory(page, { existing = false, fromUploads = false, refresh = false,
                                          verifyOnly = false, timeout = 12_000 } = {}) {
  const table = page.getByRole("table")
    .filter({ has: page.getByRole("columnheader", { name: /^original filename$/i }) })
    .filter({ has: page.getByRole("columnheader", { name: /^status$/i }) });
  const navigation = { waitUntil: "domcontentloaded", timeout: 15_000 };
  try {
    if (existing || fromUploads) await checkVerification(page);
    if (verifyOnly) {
      if (matches(page, HISTORY) && await table.isVisible()) return table;
      throw new VerificationRequired("Waiting for the Dreamstime Upload History table.");
    }
    if (fromUploads) {
      await page.getByRole("link", { name: "Uploads history", exact: true }).click({ timeout: 8000 });
    } else if (!existing) {
      await page.goto(HISTORY, navigation);
    } else if (refresh && await table.isVisible()) {
      await page.reload(navigation);
    }
    const deadline = Date.now() + timeout;
    while (true) {
      await checkVerification(page);
      if (matches(page, HISTORY) && await table.isVisible()) return table;
      if (Date.now() >= deadline) break;
      await new Promise(resolve => setTimeout(resolve, 250));
    }
  } catch (error) {
    if (error instanceof VerificationRequired) throw error;
    await checkVerification(page);
    if (error.name !== "TimeoutError") throw error;
  }
  const currentPath = new URL(page.url()).pathname;
  throw new VerificationRequired(`Dreamstime Upload History table is missing (${currentPath}). Open Uploads history in Edge.`);
}

async function readRows(table) {
  return table.getByRole("row").evaluateAll(rows => rows.flatMap(row => {
    const cells = Array.from(row.querySelectorAll("td"), cell => cell.innerText.trim());
    return cells.length === 4 ? [[cells[2], cells[3]]] : [];
  }));
}

async function readPager(jump) {
  return jump.evaluateAll(([input]) => input ? {
    // The property changes as soon as we fill the field. The HTML value
    // changes only when Dreamstime renders the destination page.
    current: Number(input.getAttribute("value")),
    count: Number(input.getAttribute("max")),
  } : null);
}

export async function readPage(table, jump, index, currentRows, { next, timeout = 8000, guard = async () => {} } = {}) {
  const previous = JSON.stringify(currentRows);
  for (let attempt = 0; attempt < 2; attempt++) {
    await guard();
    const current = (await readPager(jump))?.current;
    if (current !== index) {
      try {
        if (attempt === 0 && current === index - 1 && await next?.isVisible()) {
          await next.click({ timeout: 3000 });
        } else {
          await jump.fill(String(index), { timeout: 3000 });
          await jump.press("Enter", { timeout: 3000 });
        }
      } catch (error) {
        if (error.name !== "TimeoutError") throw error;
      }
    }
    const deadline = Date.now() + timeout;
    while (true) {
      await guard();
      const pager = await readPager(jump);
      if (pager?.current === index) {
        const rows = await readRows(table);
        if (rows.length && JSON.stringify(rows) !== previous) return rows;
      }
      if (Date.now() >= deadline) break;
      await new Promise(resolve => setTimeout(resolve, 200));
    }
  }
  throw new Error(`Dreamstime Upload History page ${index} did not finish loading after two attempts. Click Retry Failed to check again.`);
}

async function main(cdp, refresh, verifyOnly, tableOnly) {
  const { chromium } = await loadPlaywright();
  const browser = await chromium.connectOverCDP(cdp, { timeout: 10_000 });
  const context = browser.contexts()[0];
  const pages = context.pages();
  const existing = pages.find(page => matches(page, HISTORY));
  const uploads = existing ? undefined : pages.find(page => matches(page, UPLOADS));
  let page = existing || uploads;
  let table;
  try {
    if (verifyOnly && !existing) throw new VerificationRequired("Open Dreamstime Upload History in the same Edge window.");
    page ||= await context.newPage();
    table = await openHistory(page, { existing: Boolean(existing), fromUploads: Boolean(uploads), refresh, verifyOnly });
    if (tableOnly) {
      console.log("{}");
      return;
    }
    const guard = () => checkVerification(page);
    const items = new Map();
    const jump = page.locator("input.changepage");
    const next = page.locator(".dt-next a#js-next");
    let rows = await readRows(table);
    const pager = await readPager(jump);
    const count = pager?.count || 1;
    if (count > 1 && pager.current !== 1) {
      rows = await readPage(table, jump, 1, rows, { guard });
    }
    for (let index = 1; index <= count; index++) {
      if (index > 1) rows = await readPage(table, jump, index, rows, { next, guard });
      for (const [name, status] of rows) {
        if (!items.has(name)) items.set(name, status);
      }
    }
    await guard();
    if (!matches(page, HISTORY) || !await table.isVisible()) {
      throw new VerificationRequired("Dreamstime Upload History disappeared while checking its records.");
    }
    console.log(JSON.stringify(Object.fromEntries(items)));
  } catch (error) {
    if (!(error instanceof VerificationRequired) && table &&
        (!matches(page, HISTORY) || !await table.isVisible().catch(() => true))) {
      error = new VerificationRequired("Dreamstime Upload History disappeared while checking its records.");
    }
    if (error instanceof VerificationRequired && !verifyOnly) await page?.bringToFront().catch(() => {});
    throw error;
  } finally {
    await browser.close();
  }
}

if (isMain) {
  main(process.argv[2], process.argv.includes("--refresh"), process.argv.includes("--verification-wait"),
       process.argv.includes("--table-only")).catch(error => {
    console.error(error.message);
    process.exitCode = error instanceof VerificationRequired ? 3 : 1;
  });
}
