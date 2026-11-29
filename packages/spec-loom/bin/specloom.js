#!/usr/bin/env node
// SpecLoom on any machine with Docker:  npx spec-loom up
// Writes ~/.specloom/docker/{docker-compose.yml,.env,packs/}, pulls the published images and opens the portal.
"use strict";

const { spawnSync } = require("node:child_process");
const crypto = require("node:crypto");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");

const PKG = require("../package.json");
const ROOT = path.resolve(__dirname, "..");
const HOME = process.env.SPECLOOM_DOCKER_HOME || path.join(os.homedir(), ".specloom", "docker");
const ENV_FILE = path.join(HOME, ".env");
const COMPOSE_FILE = path.join(HOME, "docker-compose.yml");
const REGISTRY = process.env.SPECLOOM_REGISTRY || "ghcr.io/girish2408";

// ------------------------------------------------------------------ helpers

function say(msg) {
  process.stdout.write(`${msg}\n`);
}

function fail(msg, code = 1) {
  process.stderr.write(`✗ ${msg}\n`);
  process.exit(code);
}

function run(cmd, args, opts = {}) {
  const res = spawnSync(cmd, args, { stdio: opts.quiet ? "pipe" : "inherit", encoding: "utf8", ...opts });
  return { code: res.status === null ? 1 : res.status, out: `${res.stdout || ""}${res.stderr || ""}` };
}

function compose(args, opts = {}) {
  return run("docker", ["compose", "--project-directory", HOME, "-f", COMPOSE_FILE, ...args], opts);
}

function readEnv() {
  const values = {};
  if (!fs.existsSync(ENV_FILE)) return values;
  for (const line of fs.readFileSync(ENV_FILE, "utf8").split(/\r?\n/)) {
    const m = line.match(/^\s*([A-Z0-9_]+)\s*=\s*(.*)\s*$/);
    if (m) values[m[1]] = m[2];
  }
  return values;
}

function writeEnv(values) {
  const lines = [
    "# SpecLoom (npx spec-loom). Model keys are added in the portal: Settings → Keys (stored sealed, not here).",
    ...Object.entries(values).map(([k, v]) => `${k}=${v}`),
    "",
  ];
  fs.writeFileSync(ENV_FILE, lines.join("\n"), { mode: 0o600 });
  fs.chmodSync(ENV_FILE, 0o600);
}

function random(prefix = "") {
  return prefix + crypto.randomBytes(32).toString("base64url");
}

function parseArgs(argv) {
  const opts = { _: [] };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a.startsWith("--")) {
      const [k, v] = a.slice(2).split("=");
      const next = argv[i + 1];
      if (v !== undefined) opts[k] = v;
      else if (next && !next.startsWith("--")) {
        opts[k] = next;
        i++;
      } else opts[k] = true;
    } else opts._.push(a);
  }
  return opts;
}

function openBrowser(url) {
  const cmd = process.platform === "darwin" ? "open" : process.platform === "win32" ? "cmd" : "xdg-open";
  const args = process.platform === "win32" ? ["/c", "start", "", url] : [url];
  try {
    spawnSync(cmd, args, { stdio: "ignore" });
  } catch {
    /* no browser: the link is printed */
  }
}

function waitForHealth(port, seconds) {
  const deadline = Date.now() + seconds * 1000;
  return new Promise((resolve) => {
    const attempt = () => {
      const req = http.get({ host: "127.0.0.1", port, path: "/health", timeout: 3000 }, (res) => {
        res.resume();
        if (res.statusCode === 200) resolve(true);
        else retry();
      });
      req.on("error", retry);
      req.on("timeout", () => {
        req.destroy();
        retry();
      });
    };
    const retry = () => (Date.now() > deadline ? resolve(false) : setTimeout(attempt, 2000));
    attempt();
  });
}

function signinUrl(env) {
  return `http://localhost:${env.SPECLOOM_PORT}/signin#token=${env.SPECLOOM_BOOTSTRAP_ADMIN_TOKEN}`;
}

// ------------------------------------------------------------------ checks

function checkDocker() {
  if (run("docker", ["version", "--format", "{{.Server.Version}}"], { quiet: true }).code !== 0) {
    fail("Docker is not running. Install Docker Desktop (or Docker Engine) and start it, then try again.");
  }
  if (run("docker", ["compose", "version"], { quiet: true }).code !== 0) {
    fail("Docker Compose v2 is missing. Update Docker Desktop, or install the compose plugin.");
  }
}

// ------------------------------------------------------------------ setup

function setup(opts) {
  fs.mkdirSync(HOME, { recursive: true });
  const env = readEnv();
  const tag = (typeof opts.version === "string" && opts.version) || env.SPECLOOM_VERSION || PKG.version;
  const workspace = path.resolve(
    (opts.workspace || env.SPECLOOM_WORKSPACE_HOST || path.join(os.homedir(), "SpecLoomProjects")).replace(/^~/, os.homedir()),
  );
  fs.mkdirSync(workspace, { recursive: true });
  const values = {
    SPECLOOM_VERSION: tag,
    SPECLOOM_IMAGE: `${REGISTRY}/spec-loom:${tag}`,
    SPECLOOM_SANDBOX_IMAGE: `${REGISTRY}/spec-loom-sandbox:${tag}`,
    SPECLOOM_PORT: String(opts.port || env.SPECLOOM_PORT || 8000),
    SPECLOOM_WORKSPACE_HOST: workspace,
    SPECLOOM_AUTH: env.SPECLOOM_AUTH || "token",
    SPECLOOM_BOOTSTRAP_ADMIN_TOKEN: env.SPECLOOM_BOOTSTRAP_ADMIN_TOKEN || random("slt_"),
    SPECLOOM_SECRET_KEY: env.SPECLOOM_SECRET_KEY || random(),
    POSTGRES_PASSWORD: env.POSTGRES_PASSWORD || random(),
    SPECLOOM_WORKERS: String(opts.workers || env.SPECLOOM_WORKERS || 1),
  };
  for (const [k, v] of Object.entries(env)) if (!(k in values)) values[k] = v; // keep the user's own settings
  if (opts.image) values.SPECLOOM_IMAGE = opts.image;
  if (opts["sandbox-image"]) values.SPECLOOM_SANDBOX_IMAGE = opts["sandbox-image"];
  writeEnv(values);
  fs.copyFileSync(path.join(ROOT, "templates", "docker-compose.yml"), COMPOSE_FILE);
  const packs = path.join(HOME, "packs");
  const bundled = path.join(ROOT, "packs");
  if (!fs.existsSync(packs) && fs.existsSync(bundled)) {
    fs.cpSync(bundled, packs, { recursive: true });
    say(`✓ Company packs copied to ${packs} — edit them to match how your company works`);
  }
  return values;
}

// ------------------------------------------------------------------ commands

async function up(opts) {
  checkDocker();
  const env = setup(opts);
  say(`→ Starting SpecLoom ${env.SPECLOOM_VERSION} (first start downloads the images; this can take a few minutes)`);
  if (compose(["up", "-d", "--pull", opts.pull === "always" ? "always" : "missing"]).code !== 0) {
    fail("docker compose up failed. Run `npx spec-loom logs` to see why.");
  }
  say("→ Waiting for the portal …");
  const healthy = await waitForHealth(Number(env.SPECLOOM_PORT), 240);
  if (!healthy) fail("SpecLoom did not become healthy in 4 minutes. Run `npx spec-loom logs api`.");
  const url = signinUrl(env);
  say(`\n✓ SpecLoom is running: http://localhost:${env.SPECLOOM_PORT}`);
  say(`  Sign in: ${url}`);
  say("  (Keep this link private: it signs you in as admin. `npx spec-loom signin` prints it again.)");
  say(`  Products are created in ${env.SPECLOOM_WORKSPACE_HOST}`);
  say("  Next: Settings → Keys → add ANTHROPIC_API_KEY (or OPENAI_API_KEY), then Start a project.");
  say("  The sandbox image is prepared in the background on first start (Settings shows its status).\n");
  if (!opts["no-open"]) openBrowser(url);
}

function needSetup() {
  if (!fs.existsSync(COMPOSE_FILE)) fail("SpecLoom is not set up yet. Run `npx spec-loom up` first.");
}

const commands = {
  up,
  start: up,
  down() {
    needSetup();
    process.exit(compose(["down"]).code);
  },
  stop() {
    commands.down();
  },
  status() {
    needSetup();
    process.exit(compose(["ps"]).code);
  },
  logs(opts) {
    needSetup();
    process.exit(compose(["logs", "--tail", "200", ...(opts.f || opts.follow ? ["-f"] : []), ...opts._.slice(1)]).code);
  },
  async upgrade(opts) {
    needSetup();
    const env = readEnv();
    const to = opts.to || PKG.version;
    say(`→ Upgrading ${env.SPECLOOM_VERSION} → ${to}`);
    await up({ ...opts, version: to, pull: "always" });
  },
  signin() {
    needSetup();
    say(signinUrl(readEnv()));
  },
  doctor() {
    const checks = [];
    const docker = run("docker", ["version", "--format", "{{.Server.Version}}"], { quiet: true });
    checks.push(["Docker running", docker.code === 0, docker.code === 0 ? docker.out.trim() : "start Docker Desktop"]);
    const comp = run("docker", ["compose", "version", "--short"], { quiet: true });
    checks.push(["Docker Compose v2", comp.code === 0, comp.out.trim() || "missing"]);
    checks.push(["Set up", fs.existsSync(COMPOSE_FILE), HOME]);
    if (fs.existsSync(COMPOSE_FILE)) {
      const ps = compose(["ps", "--format", "{{.Service}}={{.State}}"], { quiet: true });
      checks.push(["Services", /api=running/.test(ps.out), ps.out.trim().split(/\s+/).join(" ") || "not running"]);
    }
    for (const [name, ok, note] of checks) say(`${ok ? "✓" : "✗"} ${name.padEnd(18)} ${note}`);
    process.exit(checks.every((c) => c[1]) ? 0 : 1);
  },
  uninstall(opts) {
    needSetup();
    compose(["down", ...(opts.purge ? ["--volumes"] : [])]);
    if (opts.purge) {
      fs.rmSync(HOME, { recursive: true, force: true });
      say(`✓ Removed ${HOME} and SpecLoom's database and sandbox volumes. Your products folder was kept.`);
    } else {
      say("✓ Stopped. Data kept. `npx spec-loom uninstall --purge` also removes the database and settings.");
    }
  },
  version() {
    say(PKG.version);
  },
  help() {
    say(`SpecLoom ${PKG.version} — spec-driven, autonomous, governed SDLC

Usage: npx spec-loom <command> [options]

  up         Set up (first time) and start SpecLoom, then open the portal
             --port 8000  --workspace ~/SpecLoomProjects  --workers 1  --no-open  --version ${PKG.version}
  signin     Print the admin sign-in link
  status     Show the services
  logs       Show logs (add a service: api, worker, sandbox-engine, db; -f to follow)
  upgrade    Pull and start a newer version (--to <version>)
  down       Stop SpecLoom (data kept)
  doctor     Check Docker and the installation
  uninstall  Stop and remove (--purge also deletes the database and settings; products are kept)

Prefer no Docker for the portal itself? pip install spec-loom && specloom start
Settings live in ${HOME}`);
  },
};

async function main() {
  const opts = parseArgs(process.argv.slice(2));
  const name = opts._[0] || (opts.version === true ? "version" : "help");
  const fn = commands[name];
  if (!fn) fail(`Unknown command "${name}". Run: npx spec-loom help`);
  await fn(opts);
}

if (require.main === module) {
  main().catch((err) => fail(err && err.stack ? err.stack : String(err)));
}

module.exports = { parseArgs, setup, readEnv, signinUrl, HOME };
