import assert from "node:assert/strict";
import test from "node:test";

import {
  parseArgs,
  parseSubmittedAt,
  isEligible,
  chunkFilesBySize,
} from "../tools/adobe_rejected_dreamstime_playwright.mjs";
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

test("Dreamstime retry preserves the in-progress verification tab", async () => {
  const actions = [];
  const page = {
    getByRole: () => ({ filter: () => ({
      isVisible: async () => false,
      waitFor: async () => { throw new Error("timeout"); },
    }) }),
    goto: async () => actions.push("navigate"),
    reload: async () => actions.push("reload"),
    bringToFront: async () => actions.push("show"),
    locator: () => ({ innerText: async () => "Press & Hold to confirm you are a human" }),
  };
  await assert.rejects(openHistory(page, { existing: true }), /human verification/);
  assert.deepEqual(actions, ["show"]);
});

test("Dreamstime retries read a ready tab before requesting a refresh", async () => {
  const actions = [];
  const page = {
    getByRole: (role) => {
      assert.equal(role, "table");
      return { filter: ({ hasText }) => {
        assert.equal(hasText, "ORIGINAL FILENAME");
        return {
          isVisible: async () => true,
          waitFor: async () => actions.push("ready"),
        };
      } };
    },
    goto: async () => actions.push("navigate"),
    reload: async () => actions.push("reload"),
  };
  await openHistory(page, { existing: true });
  await openHistory(page, { existing: true, refresh: true });
  await openHistory(page);
  assert.deepEqual(actions, ["ready", "reload", "ready", "navigate", "ready"]);
});

test("Dreamstime opens history from the signed-in Uploads tab", async () => {
  const actions = [];
  const page = {
    getByRole: (role, options) => {
      if (role === "link") {
        assert.deepEqual(options, { name: "Uploads history", exact: true });
        return { click: async () => actions.push("click history") };
      }
      return { filter: () => ({ waitFor: async () => actions.push("table ready") }) };
    },
    goto: async () => actions.push("direct navigation"),
    bringToFront: async () => {},
  };
  await openHistory(page, { fromUploads: true });
  assert.deepEqual(actions, ["click history", "table ready"]);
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
