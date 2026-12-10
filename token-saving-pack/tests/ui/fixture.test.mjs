import { readFile } from "node:fs/promises";
import { deepStrictEqual, match } from "node:assert/strict";
import { test } from "node:test";

test("fixture covers an existing host and a missing host", async () => {
  const fixture = new URL("../fixtures/setup/host-probe.json", import.meta.url);
  const hosts = JSON.parse(await readFile(fixture, "utf8"));
  deepStrictEqual(hosts.map(({hostId, state}) => [hostId, state]), [
    ["codex", "detected"], ["claude_code", "missing"],
  ]);
});

test("the initial setup window has one scan action and a status announcement", async () => {
  const index = new URL("../../apps/setup-ui/index.html", import.meta.url);
  const markup = await readFile(index, "utf8");
  match(markup, /<button id="scan" type="button">掃描環境<\/button>/);
  match(markup, /id="message" class="message" role="status"/);
});
