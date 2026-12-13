import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import { once } from "node:events";

import { BoardStore } from "../src/store.js";

function tmpDir() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "board-store-"));
}

// A pid that is guaranteed to have exited.
async function deadPid() {
  const child = spawn(process.execPath, ["-e", ""], { stdio: "ignore" });
  const pid = child.pid;
  await once(child, "exit");
  return pid;
}

function writeLease(dir, { pid, hostname = os.hostname(), heartbeat_at = Date.now() }) {
  const lock = path.join(dir, "root.lock");
  fs.mkdirSync(lock, { recursive: true });
  fs.writeFileSync(
    path.join(lock, "lease.json"),
    JSON.stringify({ pid, hostname, acquired_at: heartbeat_at, heartbeat_at }),
  );
  return lock;
}

test("a fresh lease is not taken over even when the lock dir is older than 10s", async () => {
  const dir = tmpDir();
  const store = new BoardStore({ dir, lock_lease_ms: 30000 });
  const lock = writeLease(dir, { pid: process.pid, heartbeat_at: Date.now() });
  const old = new Date(Date.now() - 60000);
  fs.utimesSync(lock, old, old);

  await assert.rejects(
    store.withLock("root", async () => "stolen"),
    (err) => err.code === "ELOCKED",
  );
  assert.ok(fs.existsSync(lock));
});

test("an expired lease is taken over", async () => {
  const dir = tmpDir();
  const store = new BoardStore({ dir, lock_lease_ms: 1000 });
  writeLease(dir, { pid: await deadPid(), heartbeat_at: Date.now() - 5000 });

  const result = await store.withLock("root", async () => 42);
  assert.equal(result, 42);
  assert.equal(fs.existsSync(path.join(dir, "root.lock")), false);
});

test("a dead owner pid is taken over immediately, even with a fresh heartbeat", async () => {
  const dir = tmpDir();
  const store = new BoardStore({ dir, lock_lease_ms: 30000 });
  writeLease(dir, { pid: await deadPid(), heartbeat_at: Date.now() });

  const result = await store.withLock("root", async () => "ok");
  assert.equal(result, "ok");
  assert.equal(fs.existsSync(path.join(dir, "root.lock")), false);
});

test("a lock without a lease file keeps the mtime fallback", async () => {
  const dir = tmpDir();
  const store = new BoardStore({ dir });
  const lock = path.join(dir, "root.lock");
  fs.mkdirSync(lock);
  const old = new Date(Date.now() - 60000);
  fs.utimesSync(lock, old, old);

  const result = await store.withLock("root", async () => "legacy");
  assert.equal(result, "legacy");
});

test("release removes both the lease file and the lock dir", async () => {
  const dir = tmpDir();
  const store = new BoardStore({ dir });
  await store.withLock("root", async () => {
    assert.ok(fs.existsSync(path.join(dir, "root.lock", "lease.json")));
  });
  assert.equal(fs.existsSync(path.join(dir, "root.lock")), false);
});
