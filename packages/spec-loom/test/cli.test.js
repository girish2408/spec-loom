"use strict";
const { test } = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const home = fs.mkdtempSync(path.join(os.tmpdir(), "specloom-npm-"));
process.env.SPECLOOM_DOCKER_HOME = home;
const cli = require("../bin/specloom.js");

test("parses commands and options", () => {
  const o = cli.parseArgs(["up", "--port", "9000", "--no-open", "--workspace=/tmp/x"]);
  assert.deepStrictEqual(o._, ["up"]);
  assert.strictEqual(o.port, "9000");
  assert.strictEqual(o["no-open"], true);
  assert.strictEqual(o.workspace, "/tmp/x");
});

test("setup writes a private .env, keeps secrets across runs, and writes compose", () => {
  const ws = path.join(home, "ws");
  const first = cli.setup({ workspace: ws, port: "9123" });
  assert.match(first.SPECLOOM_BOOTSTRAP_ADMIN_TOKEN, /^slt_/);
  assert.ok(first.SPECLOOM_SECRET_KEY.length > 30 && first.POSTGRES_PASSWORD.length > 30);
  assert.match(first.SPECLOOM_IMAGE, /spec-loom:\d+\.\d+\.\d+$/);
  assert.strictEqual((fs.statSync(path.join(home, ".env")).mode & 0o777).toString(8), "600");
  assert.ok(fs.existsSync(path.join(home, "docker-compose.yml")) && fs.existsSync(ws));
  const again = cli.setup({});
  assert.strictEqual(again.SPECLOOM_BOOTSTRAP_ADMIN_TOKEN, first.SPECLOOM_BOOTSTRAP_ADMIN_TOKEN);
  assert.strictEqual(again.SPECLOOM_PORT, "9123");
  assert.strictEqual(cli.signinUrl(again), `http://localhost:9123/signin#token=${first.SPECLOOM_BOOTSTRAP_ADMIN_TOKEN}`);
});

test("--version flag alone does not become an image tag", () => {
  const v = cli.setup({ version: true });
  assert.doesNotMatch(v.SPECLOOM_IMAGE, /:true$/);
});
