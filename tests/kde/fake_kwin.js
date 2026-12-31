// what kwin gives a script, as far as agent/focus_kwin.cpp uses it. lines of json on stdin and stdout
const fs = require("fs"), rl = require("readline"), say = o => fs.writeSync(1, JSON.stringify(o) + "\n");
const u = n => `{0000000${n}-aaaa-bbbb-cccc-000000000000}`, id = n => ({ toString: () => u(n) });
const W = (n, pid, cls, more) => { let m = false; return Object.defineProperty({ internalId: id(n), pid, resourceClass: cls, desktopFileName: "org.test." + cls, normalWindow: true, minimizable: true, ...more }, "minimized", { get: () => m, set(v) { if (this.minimizable && m !== v) { m = v; say({ min: u(n), on: v }); } } }); };
const wins = [W(1, 101, "game"), W(2, 102, "writer"), W(3, 103, "panel", { normalWindow: false, specialWindow: true }), W(4, 104, "stuck", { minimizable: false }), W(5, 105, "ask", { normalWindow: false, dialog: true })];
const waiting = []; const workspace = process.argv[3] === "5" ? { clientList: () => wins } : { windowList: () => wins };
const callDBus = (name, path, iface, method, arg, cb) => { waiting.push(cb); say({ call: [name, path, iface, method, arg] }); };
rl.createInterface({ input: process.stdin }).on("line", l => { const m = JSON.parse(l); if ("reply" in m) waiting.shift()(m.reply); if (m.back) wins.find(w => "" + w.internalId === m.back).minimized = false; }).on("close", () => process.exit());
new Function("workspace", "callDBus", fs.readFileSync(process.argv[2], "utf8"))(workspace, callDBus);
