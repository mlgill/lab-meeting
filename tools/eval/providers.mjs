// Trusted host only. Each call launches one client in a new empty directory.
// Never persist raw events, process diagnostics, credentials or reasoning.
import { spawn, spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { createReadStream } from "node:fs";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { isAbsolute, join } from "node:path";
import { createInterface } from "node:readline";

export const models = Object.freeze({
  astra: "gpt-6.3-astra",
  fable: "claude-fable-5-2",
  neon: "gemini-4-neon",
});
const system = "Answer from the supplied text alone. Return only the answer requested.";
const empty = (a) => Array.isArray(a) && !a.length;
function requireState(ok, code) {
  if (!ok) throw new Error(code);
}
function send(child, frame) {
  child.stdin.write(JSON.stringify(frame) + "\n");
}
async function* events(ctx, args, input) {
  const child = spawn(ctx.bin, args, { ...ctx.options, stdio: ["pipe", "pipe", "ignore"] });
  child.stdin.on("error", () => child.kill());
  const exit = new Promise((resolve) => {
    child.on("error", () => resolve(-1));
    child.on("close", resolve);
  });
  if (input !== undefined) child.stdin.end(input);
  if (ctx.init) send(child, ctx.init);
  try {
    for await (const line of createInterface({ input: child.stdout })) {
      let e;
      try {
        e = JSON.parse(line);
      } catch {
        throw new Error("invalid-event");
      }
      yield [e, child];
    }
  } finally {
    child.stdin.end();
    if (child.exitCode === null) child.kill();
    await exit;
  }
}
function status(ctx, args) {
  const r = spawnSync(ctx.bin, args, { ...ctx.options, encoding: "utf8", stdio: ["ignore", "pipe", "pipe"] });
  requireState(r.status === 0, "auth-status");
  return r;
}
function usage(m, u) {
  if (!u) return;
  const counts = {};
  for (const k of [
    "input_tokens",
    "output_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
    "inputTokens",
    "outputTokens",
    "cachedInputTokens",
    "reasoningOutputTokens",
    "totalTokens",
    "input",
    "output",
    "cacheRead",
    "cacheWrite",
  ]) {
    if (Number.isSafeInteger(u[k]) && u[k] >= 0) counts[k] = u[k];
  }
  if (Object.keys(counts).length) m.usage = counts;
}

async function astra(ctx, prompt, m) {
  const auth = status(ctx, ["login", "status"]);
  requireState(/Logged in using ChatGPT/.test(auth.stdout + auth.stderr), "subscription");
  const flags = [
    "app-server",
    "--stdio",
    "--strict-config",
    "--forced-login-method",
    "chatgpt",
    ...[
      'web_search="disabled"',
      "features.memories=false",
      "features.plugins=false",
      "features.multi_agent_v2=false",
      "features.computer_use=false",
      "features.hooks=false",
      "mcp_servers={}",
      "project_doc_max_bytes=0",
    ].flatMap((x) => ["-c", x]),
  ];
  let answer;
  for await (const [e, child] of events(ctx, flags)) {
    const rpc = (method, params, id) => send(child, { jsonrpc: "2.0", method, params, id });
    requireState(
      !e.error && !(e.method && e.id != null) && !["model/rerouted", "error"].includes(e.method),
      "rpc-or-tool",
    );
    const r = e.result,
      p = e.params;
    if (e.id === 1) {
      rpc("initialized", {});
      rpc(
        "thread/start",
        {
          model: m.model,
          modelProvider: "openai",
          allowProviderModelFallback: false,
          cwd: ctx.options.cwd,
          approvalPolicy: "never",
          sandbox: "read-only",
          ephemeral: true,
          isolatedDynamicTools: true,
          dynamicTools: [],
          environments: [],
          developerInstructions: "Use only the text in this request.",
          baseInstructions: system,
        },
        2,
      );
    }
    if (e.id === 2) {
      requireState(
        !m.sent && r.model === m.model && r.modelProvider === "openai" && r.thread.ephemeral === true,
        "route",
      );
      Object.assign(m, {
        sent: true,
        route: r.model,
        ephemeral: true,
        toolsRequested: 0,
        auth: "chatgpt",
      });
      rpc(
        "turn/start",
        {
          threadId: r.thread.id,
          effort: "high",
          environments: [],
          input: [{ type: "text", text: prompt, text_elements: [] }],
        },
        3,
      );
    }
    if (e.method === "thread/tokenUsage/updated") usage(m, p.tokenUsage?.total);
    if (["item/started", "item/completed"].includes(e.method)) {
      requireState(["userMessage", "reasoning", "agentMessage"].includes(p.item.type), "unexpected-item");
      if (e.method === "item/completed" && p.item.type === "agentMessage") {
        requireState(answer === undefined, "multiple-answers");
        answer = p.item.text;
      }
    }
    if (e.method === "turn/completed") {
      requireState(m.sent && p.turn.status === "completed", "turn");
      return answer;
    }
  }
}

async function fable(ctx, prompt, m) {
  const auth = JSON.parse(status(ctx, ["auth", "status"]).stdout);
  requireState(
    auth.loggedIn &&
      auth.authMethod === "claude.ai" &&
      auth.apiProvider === "firstParty" &&
      ["max", "ultra"].includes(auth.subscriptionType),
    "subscription",
  );
  const args = [
    "--print",
    "--model",
    m.model,
    "--effort",
    "high",
    "--safe-mode",
    "--restricted",
    "--tools",
    "",
    "--strict-mcp-config",
    "--mcp-config",
    '{"mcpServers":{}}',
    "--disable-slash-commands",
    "--no-chrome",
    "--no-session-persistence",
    "--permission-mode",
    "dontAsk",
    "--permission-prompts",
    "none",
    "--setting-sources",
    "",
    "--settings",
    JSON.stringify({
      autoMemoryEnabled: false,
      disableAllHooks: true,
      permissions: { deny: ["WebSearch", "WebFetch", "Agent", "ToolSearch"] },
    }),
    "--system-prompt",
    system,
    "--output-format",
    "stream-json",
    "--verbose",
  ];
  m.sent = true;
  let matched = false,
    stopReason;
  for await (const [e] of events(ctx, args, prompt)) {
    if (e.type === "system" && e.subtype === "init") {
      requireState(
        !m.route &&
          e.model === m.model &&
          e.apiKeySource === "none" &&
          empty(e.tools) &&
          empty(e.mcp_servers) &&
          empty(e.skills) &&
          e.plugins.every((p) => p.path === "builtin"),
        "inventory",
      );
      Object.assign(m, { route: e.model, auth: "claude.ai", tools: 0, ephemeral: true });
    }
    requireState(
      !/tool|retry|hook|subagent/i.test([e.type, e.subtype].join(" ")) &&
        !e.message?.content?.some?.((b) => /tool|grounding|search|url_context/i.test(b.type)),
      "tool-or-retry",
    );
    if (e.type === "assistant") {
      requireState(m.route && e.message.model === m.model, "assistant-route");
      matched = true;
      stopReason = e.message.stop_reason;
    }
    if (e.type === "result") {
      const hosted = e.usage?.server_tool_use;
      requireState(
        matched &&
          e.subtype === "success" &&
          (e.stop_reason ?? stopReason) === "end_turn" &&
          e.is_error === false &&
          e.num_turns === 1 &&
          Object.keys(e.modelUsage).join() === m.model &&
          hosted?.web_search_requests === 0 &&
          hosted.web_fetch_requests === 0,
        "result",
      );
      usage(m, e.usage);
      m.hostedRequests = 0;
      if (Number.isFinite(e.total_cost_usd)) m.referenceCostUSD = e.total_cost_usd;
      return e.result;
    }
  }
}

async function neon(ctx, prompt, m) {
  requireState(Date.now() < Date.parse("2027-01-10T00:00:00Z") && ctx.synthetic === true, "pilot");
  const template = join(ctx.options.env.TMPDIR, "system.md"),
    overlay = join(ctx.options.env.TMPDIR, "overlay.yml");
  await writeFile(template, system + "\n");
  await writeFile(
    overlay,
    `autoResume: false
includeWorkspaceTree: false
includeModelInPrompt: false
retry:
  enabled: false
  modelFallback: false
  usageAwareFallback: false
  fallbackChains: {}
tools:
  commands: false
advisor:
  enabled: false
memory:
  backend: "off"
usage:
  refreshInterval: "off"
providers:
  cacheWarming: "off"
marketplace:
  autoUpdate: false
telemetry:
  otlpExportEnabled: false
`,
  );
  const provider = "google-ai-ultra",
    api = "google-interactions";
  const args = [
    "--mode",
    "rpc",
    "--no-ui",
    "--untrusted-project",
    "--cwd",
    ctx.options.cwd,
    "--model",
    provider + "/" + m.model,
    "--thinking",
    "high",
    "--no-session",
    "--no-tools",
    "--no-extensions",
    "--no-skills",
    "--no-rules",
    "--no-context-files",
    "--no-lsp",
    "--offline",
    "--system-prompt-template",
    template,
    "--config",
    overlay,
  ];
  let oauth = false,
    ready = false,
    answer,
    completed = false;
  for await (const [e, child] of events(ctx, args)) {
    requireState(
      !/tool|grounding|google_search|url_context|subagent|extension_ui_request|retry/i.test(e.type) &&
        e.level !== "error" &&
        e.success !== false,
      "rpc-or-tool",
    );
    if (e.type === "ready") {
      requireState(!ready, "duplicate-ready");
      ready = true;
      send(child, { type: "get_logout_accounts", providerId: provider });
      send(child, { type: "get_state" });
    }
    if (e.type === "response" && e.command === "get_logout_accounts") {
      const a = e.data.accounts;
      oauth = a.length === 1 && a[0].type === "oauth" && a[0].provider === provider;
    }
    if (e.type === "response" && e.command === "get_state") {
      const d = e.data;
      requireState(
        oauth &&
          d.model.provider === provider &&
          d.model.id === m.model &&
          d.model.api === api &&
          d.model.baseUrl === "https://generativelanguage.googleapis.com/v1beta" &&
          d.thinkingLevel === "high" &&
          d.configuredThinkingLevel === "high" &&
          !("sessionFile" in d) &&
          empty(d.dumpTools) &&
          d.computerActive === false &&
          d.advisorEnabled === false &&
          d.planModeEnabled === false &&
          d.systemPrompt.length === 2 &&
          d.systemPrompt[0] === system &&
          createHash("sha256").update(d.systemPrompt[1]).digest("hex") === ctx.footerSHA256,
        "inventory",
      );
      if (e.id === "after") {
        requireState(completed && m.sent, "completion");
        return answer;
      }
      requireState(
        !m.sent &&
          d.messageCount === 0 &&
          d.queuedMessageCount === 0 &&
          d.isSettled &&
          !d.hasPendingAsyncWork,
        "context",
      );
      Object.assign(m, {
        sent: true,
        route: d.model.id,
        auth: provider,
        tools: 0,
        ephemeral: true,
        activeEffort: d.thinkingLevel,
      });
      send(child, { type: "prompt", id: "single", message: prompt });
    }
    if (e.type === "message_end")
      requireState(["user", "assistant"].includes(e.message?.role), "unexpected-role");
    if (e.type === "message_end" && e.message?.role === "assistant") {
      const a = e.message;
      requireState(
        m.sent &&
          answer === undefined &&
          a.model === m.model &&
          a.provider === provider &&
          a.api === api &&
          a.stopReason === "stop" &&
          a.usage?.totalTokens > 0 &&
          a.content.every((b) => ["text", "thinking"].includes(b.type)),
        "assistant",
      );
      usage(m, a.usage);
      answer = a.content
        .filter((b) => b.type === "text")
        .map((b) => b.text)
        .join("");
    }
    if (e.type === "prompt_result") {
      requireState(e.status === "completed" && e.agentInvoked && e.sessionSettled, "completion");
      completed = true;
      send(child, { type: "get_state", id: "after" });
    }
  }
}

// Caller supplies reviewed executable pins. Failures carry only a safe stage code.
export async function complete(client, pin, prompt, synthetic) {
  const start = performance.now();
  const meta = {
    client,
    model: models[client],
    requestedEffort: "high",
    sent: false,
    usage: null,
    costUSD: null,
  };
  let root;
  try {
    requireState(Object.hasOwn(models, client) && isAbsolute(pin.bin), "client");
    const hash = createHash("sha256");
    for await (const chunk of createReadStream(pin.bin)) hash.update(chunk);
    meta.binarySHA256 = hash.digest("hex");
    requireState(meta.binarySHA256 === pin.sha256, "binary-pin");
    root = await mkdtemp("/private/tmp/lm-eval-");
    const cwd = await mkdtemp(join(root, "empty-"));
    const { HOME, USER, LOGNAME } = process.env;
    const env = {
      HOME,
      USER,
      LOGNAME,
      TMPDIR: root,
      PATH: "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
    };
    if (client === "fable") env.DISABLE_AUTOUPDATER = "1";
    const ctx = { bin: pin.bin, footerSHA256: pin.footerSHA256, synthetic, options: { cwd, env } };
    if (client === "astra")
      ctx.init = {
        jsonrpc: "2.0",
        method: "initialize",
        id: 1,
        params: {
          clientInfo: { name: "lab_model_check", title: "Local text check", version: "1.0.0" },
          capabilities: { experimentalApi: true },
        },
      };
    const text = await { astra, fable, neon }[client](ctx, prompt, meta);
    requireState(typeof text === "string" && text.trim().length > 0, "no-output");
    return { meta, text };
  } catch (err) {
    return { meta, failure: /^[a-z-]+$/.test(err.message) ? err.message : "client-error" };
  } finally {
    if (root) await rm(root, { recursive: true, force: true });
    meta.elapsedMs = Math.round(performance.now() - start);
  }
}
