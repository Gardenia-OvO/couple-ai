import test from "node:test";
import assert from "node:assert/strict";
import { receiptQueue } from "../src/receipts.js";

const id = "23bcc73a-948e-4819-bac6-e9ed6b19ef14";
const scope = ["server", "account-a", 7];
function store() {
  const data = new Map();
  return { data, getItem: k => data.get(k), setItem: (k, v) => data.set(k, v), removeItem: k => data.delete(k) };
}

test("离线取消覆盖排程，重启后只补报本账号本空间的最终状态", async () => {
  const storage = store();
  const notices = [];
  const offline = receiptQueue(storage, async () => { throw Error("offline"); }, m => notices.push(m));
  await offline.activate(...scope);
  await offline.report(id, "scheduled");
  await offline.report(id, "cancelled");
  await offline.report(id, "scheduled");
  assert.match(notices.at(-1), /重试/);
  offline.activate();
  assert.deepEqual(JSON.parse([...storage.data.values()][0]), [[id, "cancelled"]]);
  const sent = [];
  const next = receiptQueue(storage, async (...args) => sent.push(args), () => {});
  await next.activate("other", "account-a", 7);
  await next.activate("server", "account-b", 7);
  await next.activate("server", "account-a", 9);
  assert.deepEqual(sent, []);
  await next.activate(...scope);
  await next.flush();
  assert.deepEqual(sent, [[7, id, "cancelled"]]);
  assert.equal(storage.data.size, 0);
});

test("在途旧回执返回时不覆盖新状态，网络恢复后串行重试", async () => {
  let finish;
  const storage = store();
  const sent = [];
  const q = receiptQueue(storage, async (_, __, state) => {
    sent.push(state);
    if (state === "scheduled") await new Promise(resolve => { finish = resolve; });
  }, () => {});
  q.activate(...scope);
  const sending = q.report(id, "scheduled");
  await q.report(id, "received");
  await q.flush();
  finish();
  await sending;
  await q.flush();
  assert.deepEqual(sent, ["scheduled", "received"]);
  assert.equal(storage.data.size, 0);
});

test("失效记录不死循环，临时错误保留，切换身份后旧请求不清理新队列", async () => {
  let status = 503;
  let finish;
  const storage = store();
  const q = receiptQueue(storage, async () => {
    if (status) throw Object.assign(Error(), { status });
    await new Promise(resolve => { finish = resolve; });
  }, () => {});
  q.activate(...scope);
  await q.report(id, "scheduled");
  assert.equal(storage.data.size, 1);
  status = 0;
  const pending = q.flush();
  q.activate("server", "account-b", 7);
  finish();
  await pending;
  assert.equal(storage.data.size, 1);
  status = 404;
  await q.activate(...scope);
  assert.equal(storage.data.size, 0);
});
