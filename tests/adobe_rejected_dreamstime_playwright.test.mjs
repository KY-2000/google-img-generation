import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import test from "node:test";

import {
  parseArgs,
  parseSubmittedAt,
  isEligible,
  chunkFilesBySize,
  readAstRejection,
  scanAdobe,
} from "../tools/adobe_rejected_dreamstime_playwright.mjs";

test("AST-only scan accepts image filenames even when Adobe has no submission date", () => {
  assert.equal(parseArgs(["--scan-output", "scan.json", "--ast-images"]).astImages, true);
  const detail = "Asset title\nFile ID: 1234\nOriginal name: AST991234_alt.JPG\nQUALITY ISSUES";
  assert.deepEqual(readAstRejection(detail), {
    original_name: "AST991234_alt.JPG", reason: "QUALITY ISSUES",
  });
  assert.equal(readAstRejection(detail.replace("AST991234_alt.JPG", "sample.jpg")), null);
  assert.equal(readAstRejection(detail.replace("AST991234_alt.JPG", "AST991234.mp4")), null);
});

test("Adobe rejection scan reads the selected file on page two", async () => {
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), "adobe-rejections-"));
  try {
    const scanOutput = path.join(directory, "scan.json");
    let pageNumber = 1;
    let selected = 0;
    const thumbnail = () => `https://example.invalid/220_F_${pageNumber}_thumbnail.jpg`;
    const detail = () => `File ID: ${selected}\nOriginal name: AST00000${selected}.png\nQUALITY ISSUES`;
    const panel = { first: () => ({ innerText: async () => detail() }) };
    const image = { getAttribute: async () => thumbnail(), evaluate: async () => { selected = pageNumber; } };
    const images = { count: async () => 1, first: () => image, nth: () => image };
    const next = { last: () => next, count: async () => 1, isEnabled: async () => pageNumber < 2,
                   evaluate: async () => false, click: async () => { pageNumber += 1; } };
    const page = {
      goto: async () => {}, waitForTimeout: async () => {},
      locator: (selector) => ({ body: { innerText: async () => "Not accepted" },
        'img[alt="thumbnail"]': images, ".content-tagger__form--content": panel })[selector],
      getByText: () => next,
      waitForFunction: async (_predicate, expected) => {
        if (typeof expected === "object") assert.equal(expected.expectedFileId, String(selected));
        else assert.notEqual(expected, thumbnail());
      },
    };
    await scanAdobe(page, { astImages: true, days: 14, timeout: 1000, scanOutput }, directory);
    assert.deepEqual(JSON.parse(fs.readFileSync(scanOutput, "utf8")).map(item => item.original_name),
                     ["AST000001.png", "AST000002.png"]);
  } finally {
    fs.rmSync(directory, { recursive: true });
  }
});
import { openHistory, readPage } from "../tools/dreamstime_upload_history.mjs";

test("Dreamstime pagination waits for the rendered page and its populated rows", async () => {
  const pages = [null, "1", "2", "2"];
  const nextRows = [["AST990325.jpg", "Processed with image ID 10"]];
  const snapshots = [[], nextRows];
  const table = { getByRole: () => ({ evaluateAll: async () => snapshots.shift() }) };
  const jump = {
    fill: async value => assert.equal(value, "2"),
    press: async key => assert.equal(key, "Enter"),
    evaluateAll: async read => {
      const rendered = pages.shift();
      return read(rendered === null ? [] : [{ value: "2", getAttribute: () => rendered }]);
    },
  };
  assert.deepEqual(await readPage(table, jump, 2, [["old.jpg", "Processed"]]), nextRows);
  assert.equal(snapshots.length, 0);
});

test("Dreamstime retries a stalled next-page button with a jump to the same page", async () => {
  const actions = [];
  let rendered = 1;
  const original = [["old.jpg", "Processed"]];
  const replacement = [["new.jpg", "Processed"]];
  const table = { getByRole: () => ({ evaluateAll: async () => rendered === 1 ? original : replacement }) };
  const jump = {
    evaluateAll: async read => read([{ getAttribute: name => name === "value" ? rendered : 3 }]),
    fill: async value => actions.push(`fill ${value}`),
    press: async key => { actions.push(key); rendered = 2; },
  };
  const next = { isVisible: async () => true, click: async () => actions.push("next") };

  assert.deepEqual(await readPage(table, jump, 2, original, { next, timeout: 0 }), replacement);
  assert.deepEqual(actions, ["next", "fill 2", "Enter"]);
});

test("Dreamstime does not navigate again while the destination rows are still rendering", async () => {
  const actions = [];
  let rendered = 1;
  let reads = 0;
  const original = [["old.jpg", "Processed"]];
  const replacement = [["new.jpg", "Processed"]];
  const table = { getByRole: () => ({ evaluateAll: async () => ++reads === 1 ? original : replacement }) };
  const jump = {
    evaluateAll: async read => read([{ getAttribute: name => name === "value" ? rendered : 3 }]),
    fill: async value => actions.push(`fill ${value}`),
    press: async key => actions.push(key),
  };
  const next = { isVisible: async () => true, click: async () => { actions.push("next"); rendered = 2; } };

  assert.deepEqual(await readPage(table, jump, 2, original, { next, timeout: 0 }), replacement);
  assert.deepEqual(actions, ["next"]);
});

const uploadsUrl = "https://www.dreamstime.com/upload";
const historyUrl = `${uploadsUrl}/uploads-history`;

function historyTab({ url = historyUrl, tableVisible = true, challengeVisible = false, embedded = false } = {}) {
  const actions = [];
  const table = {
    filter: () => table,
    isVisible: async () => tableVisible,
  };
  const frame = visible => ({ getByText: () => ({ first: () => ({ isVisible: async () => visible }) }) });
  const main = frame(challengeVisible && !embedded);
  const embeddedFrame = { ...frame(challengeVisible), frameElement: async () => ({
    isVisible: async () => true, dispose: async () => {},
  }) };
  const page = {
    url: () => url,
    frames: () => embedded ? [main, embeddedFrame] : [main],
    mainFrame: () => main,
    getByRole: (role, options) => {
      if (role === "table") return table;
      if (role === "columnheader") return options.name;
      assert.equal(role, "link");
      assert.deepEqual(options, { name: "Uploads history", exact: true });
      return { click: async () => { actions.push("click history"); url = historyUrl; } };
    },
    goto: async target => { actions.push("navigate"); url = target; },
    reload: async () => actions.push("reload"),
    bringToFront: async () => actions.push("show"),
  };
  return { page, table, actions };
}

test("Dreamstime leaves a visible verification overlay in place even over a ready table", async () => {
  const { page, actions } = historyTab({ challengeVisible: true, embedded: true });
  await assert.rejects(openHistory(page, { existing: true, refresh: true }), /human verification/);
  await assert.rejects(openHistory(page, { existing: true, verifyOnly: true }), /human verification/);
  assert.deepEqual(actions, []);
});

test("Dreamstime keeps waiting if the URL is right but the table has not rendered", async () => {
  const { page, actions } = historyTab({ tableVisible: false });
  await assert.rejects(openHistory(page, { existing: true, verifyOnly: true }), /Waiting for.*table/);
  assert.deepEqual(actions, []);
});

test("Dreamstime does not accept a lookalike table on a different route", async () => {
  const { page } = historyTab({ url: "https://www.dreamstime.com/account/online-files" });
  await assert.rejects(openHistory(page, { existing: true, verifyOnly: true }), /Waiting for.*table/);
});

test("Dreamstime requests help when the table is missing even without a challenge", async () => {
  const { page } = historyTab({ tableVisible: false });
  await assert.rejects(openHistory(page, { existing: true, timeout: 0 }), /table is missing/);
});

test("Dreamstime retries read a ready tab before requesting a refresh", async () => {
  const { page, table, actions } = historyTab();
  assert.equal(await openHistory(page, { existing: true }), table);
  assert.equal(await openHistory(page, { existing: true, refresh: true }), table);
  assert.equal(await openHistory(page, { existing: true, refresh: true, verifyOnly: true }), table);
  assert.equal(await openHistory(page), table);
  assert.deepEqual(actions, ["reload", "navigate"]);
});

test("Dreamstime opens history from the signed-in Uploads tab", async () => {
  const { page, table, actions } = historyTab({ url: uploadsUrl });
  assert.equal(await openHistory(page, { fromUploads: true }), table);
  assert.deepEqual(actions, ["click history"]);
});

test("parses recent Adobe relative submission dates", () => {
  const now = new Date("2026-09-04T00:00:00Z");
  assert.equal(parseSubmittedAt("Submitted 11 days ago", now).toISOString(), "2026-08-24T00:00:00.000Z");
  assert.equal(isEligible(parseSubmittedAt("11 days ago", now), new Date("2026-08-21T00:00:00Z")), true);
  assert.equal(isEligible(parseSubmittedAt("20 days ago", now), new Date("2026-08-21T00:00:00Z")), false);
});

test("CDP upload chunks remain below transfer limit", () => {
  const sizes = new Map([["a.png", 30], ["b.png", 20], ["c.png", 10]]);
  assert.deepEqual(chunkFilesBySize(["a.png", "b.png", "c.png"], 45, (p) => sizes.get(p)), [["a.png"], ["b.png", "c.png"]]);
});

test("final commercial submission is opt-in", () => {
  const normal = parseArgs(["--cdp", "http://127.0.0.1:9222", "--scan-output", "scan.json"]);
  assert.equal(normal.submitCommercial, false);
  const submit = parseArgs(["--cdp", "http://127.0.0.1:9222", "--manifest", "m.json", "--submit-commercial"]);
  assert.equal(submit.submitCommercial, true);
});

test("explicit cutoff is parsed and retained", () => {
  const args = parseArgs(["--scan-output", "scan.json", "--since", "2026-08-21T00:00:00+08:00"]);
  assert.equal(args.since, "2026-08-21T00:00:00+08:00");
  assert.throws(() => parseArgs(["--scan-output", "scan.json", "--since", "not-a-date"]), /invalid --since/);
});
