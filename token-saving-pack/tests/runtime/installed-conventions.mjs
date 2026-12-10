import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, readFile, realpath, rm, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { basename, dirname, join, resolve } from "node:path";

assert.ok(process.argv[2], "Pass the tsp executable");
const tsp = resolve(process.argv[2]);
const scratch = await mkdtemp(join(tmpdir(), "tsp-conventions-"));

function run(args, input = "", env = process.env) {
  return new Promise((complete, reject) => {
    const child = spawn(tsp, args, { cwd: scratch, env, windowsHide: true,
      stdio: [input ? "pipe" : "ignore", "pipe", "pipe"] });
    const out = [];
    const err = [];
    child.stdout.on("data", data => out.push(data));
    child.stderr.on("data", data => err.push(data));
    child.stdin?.on("error", reject);
    child.on("error", reject);
    child.on("close", code => complete({ code, stdout: Buffer.concat(out).toString(), stderr: Buffer.concat(err).toString() }));
    child.stdin?.end(input);
  });
}

function result(output) {
  assert.equal(output.code, 0, output.stderr);
  return JSON.parse(output.stdout);
}

const note = join(scratch, "DEVNOTE.md");
const candidatePath = join(scratch, "candidate.json");
const snapshot = status => `### 需求狀態\n- ${status}\n\n### 未解問題\n- 暫無\n\n### 關鍵技術決策（當前有效）\n- 沿用既有 CLI\n\n### 已知地雷（仍需注意）\n- 保留既有設定\n\n### 驗證與下一步\n- 已執行功能測試`;
const history = delta => `### 本次做了什麼（增量）\n${delta}\n\n### 本次重大技術決策\n（本次無新增）\n\n### 本次失敗經驗與填坑\n（本次無新增）`;
const getBase = async () => result(await run(["devnote", "prepare", scratch]));
const apply = async candidate => {
  await writeFile(candidatePath, JSON.stringify(candidate));
  return run(["devnote", "apply", scratch, candidatePath]);
};

try {
  assert.equal((await getBase()).base_sha256, null);
  const first = { base_sha256: null, timestamp: "2026-12-10 09:30", title: "開始實作", snapshot: snapshot("[ ] 驗證安裝"), history: history("建立安裝流程。") };
  assert.equal(result(await apply(first)).snapshot_changed, true);
  const original = await readFile(note, "utf8");
  const carriedHistory = original.slice(original.indexOf("# 📜 HISTORY"));
  assert.match((await getBase()).snapshot, /驗證安裝/);
  assert.equal((await apply(first)).code, 2, "a stale base must not append the entry twice");
  const next = { ...first, base_sha256: (await getBase()).base_sha256, timestamp: "2026-12-10 09:40", title: "完成驗證", snapshot: snapshot("[x] 驗證安裝"), history: history("已驗證安裝。") };
  assert.equal(result(await apply(next)).snapshot_changed, true);
  const updated = await readFile(note, "utf8");
  assert.ok(updated.includes(carriedHistory));
  assert.ok(updated.indexOf("完成驗證") > updated.indexOf("開始實作"));
  const idle = { ...next, base_sha256: (await getBase()).base_sha256, history: history("（本次無新增）") };
  assert.equal(result(await apply(idle)).history_title, null);
  assert.equal(await readFile(note, "utf8"), updated);
  assert.equal((await apply({ ...idle, history: `${idle.history}\n# HISTORY\n` })).code, 2);
  assert.equal(await readFile(note, "utf8"), updated);
  console.log("PASS: portable DEVNOTE snapshot, append-only history, stale writes and no-op");

  if (!process.argv.includes("--skip-claude")) {
    const actualRequests = [];
    const handoff = "保留工作樹。來源 https://git-scm.com/docs/git-reset";
    const model = "claude-sonnet-5";
    const server = createServer(async (request, response) => {
      if (!request.url.startsWith("/v1/messages")) {
        response.writeHead(404).end();
        return;
      }
      const chunks = [];
      for await (const chunk of request) chunks.push(chunk);
      const body = JSON.parse(Buffer.concat(chunks));
      actualRequests.push(body);
      const usage = { input_tokens: 100, output_tokens: 20 };
      const message = { id: "msg_pack_test", type: "message", role: "assistant", model, content: [], stop_reason: null, stop_sequence: null, usage };
      if (body.stream) {
        response.writeHead(200, { "Content-Type": "text/event-stream" });
        const events = [
          { type: "message_start", message },
          { type: "content_block_start", index: 0, content_block: { type: "text", text: "" } },
          { type: "content_block_delta", index: 0, delta: { type: "text_delta", text: handoff } },
          { type: "content_block_stop", index: 0 },
          { type: "message_delta", delta: { stop_reason: "end_turn", stop_sequence: null }, usage: { output_tokens: 20 } },
          { type: "message_stop" },
        ];
        for (const event of events) response.write(`event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`);
        response.end();
      } else {
        response.writeHead(200, { "Content-Type": "application/json" });
        response.end(JSON.stringify({ ...message, content: [{ type: "text", text: handoff }], stop_reason: "end_turn" }));
      }
    });
    server.listen(0, "127.0.0.1");
    await once(server, "listening");
    try {
      const home = join(scratch, "claude");
      await mkdir(home);
      const env = {
        ...process.env,
        ANTHROPIC_BASE_URL: `http://127.0.0.1:${server.address().port}`,
        ANTHROPIC_API_KEY: "pack-loopback-fixture",
        ANTHROPIC_AUTH_TOKEN: "",
        CLAUDE_CODE_OAUTH_TOKEN: "",
        CLAUDE_CONFIG_DIR: home,
        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: "1",
        MAX_THINKING_TOKENS: "8192",
      };
      const output = await run(["web-fetch"], "查詢 Git reset 是否保留工作樹。", env);
      assert.equal(output.code, 0, output.stderr);
      assert.equal(output.stdout.trim(), handoff);
      const request = actualRequests.find(body => body.model === model);
      assert.ok(request, "Expected a request on the pinned Sonnet 5 model");
      assert.ok(request.thinking === undefined || request.thinking.type === "disabled");
      const tools = (request.tools ?? []).map(tool => tool.name);
      assert.ok(tools.some(name => /web.?search/i.test(name)), "Expected the native web search tool");
      assert.ok(tools.some(name => /web.?fetch/i.test(name)), "Expected the native web fetch tool");
      assert.ok(!tools.some(name => /^(bash|powershell|read|edit|write)$/i.test(name)));
      console.log("PASS: Claude Code sent Sonnet 5 without extended thinking, with bounded web tools");
    } finally {
      await new Promise(resolveClose => server.close(resolveClose));
    }
  }
} finally {
  const owned = await realpath(scratch);
  assert.equal(dirname(owned), await realpath(tmpdir()));
  assert.ok(basename(owned).startsWith("tsp-conventions-"));
  await rm(owned, { recursive: true, force: true });
}
