// 定位：拒绝、超时、坏坐标都要变成 null，聊天才能继续走资料里的城市。
// 不碰真的 Geolocation，把插件换成一个假对象。

import assert from "node:assert/strict";
import test from "node:test";

import { coordsFrom, currentCoords } from "../src/location.js";

const HERE = { coords: { latitude: 30.274085, longitude: 120.15507 } };

function plugin(overrides = {}) {
  const calls = [];
  const geo = {
    calls,
    async checkPermissions() {
      calls.push("check");
      return { location: "granted" };
    },
    async requestPermissions() {
      calls.push("request");
      return { location: "granted" };
    },
    async getCurrentPosition() {
      calls.push("get");
      return HERE;
    },
    ...overrides,
  };
  return geo;
}

test("coordsFrom：正常的经纬度原样留下", () => {
  assert.deepEqual(coordsFrom(HERE), { latitude: 30.274085, longitude: 120.15507 });
});

test("coordsFrom：超出范围、缺字段、不是数字，都当没有", () => {
  assert.equal(coordsFrom({ coords: { latitude: 91, longitude: 120 } }), null);
  assert.equal(coordsFrom({ coords: { latitude: 30, longitude: 181 } }), null);
  assert.equal(coordsFrom({ coords: { latitude: 30 } }), null);
  assert.equal(coordsFrom(null), null);
  assert.equal(coordsFrom({ coords: { latitude: "北", longitude: 120 } }), null);
});

test("currentCoords：已经授权就直接取，不再弹一次权限", async () => {
  const geo = plugin();
  assert.deepEqual(await currentCoords(geo), { latitude: 30.274085, longitude: 120.15507 });
  assert.deepEqual(geo.calls, ["check", "get"]);
});

test("currentCoords：还没问过就先请求权限", async () => {
  const geo = plugin({
    async checkPermissions() {
      geo.calls.push("check");
      return { location: "prompt" };
    },
  });

  assert.deepEqual(await currentCoords(geo), { latitude: 30.274085, longitude: 120.15507 });
  assert.deepEqual(geo.calls, ["check", "request", "get"]);
});

test("currentCoords：用户拒绝后不再去取坐标", async () => {
  const geo = plugin({
    async checkPermissions() {
      geo.calls.push("check");
      return { location: "denied" };
    },
  });

  assert.equal(await currentCoords(geo), null);
  assert.deepEqual(geo.calls, ["check"]);
});

test("currentCoords：请求权限时被拒绝，也不去取坐标", async () => {
  const geo = plugin({
    async checkPermissions() {
      geo.calls.push("check");
      return { location: "prompt" };
    },
    async requestPermissions() {
      geo.calls.push("request");
      return { location: "denied" };
    },
  });

  assert.equal(await currentCoords(geo), null);
  assert.deepEqual(geo.calls, ["check", "request"]);
});

test("currentCoords：插件抛错或坐标坏了，都返回 null", async () => {
  const broken = plugin({
    async getCurrentPosition() {
      throw new Error("Position unavailable");
    },
  });
  assert.equal(await currentCoords(broken), null);

  const bad = plugin({
    async getCurrentPosition() {
      return { coords: { latitude: 999, longitude: 120 } };
    },
  });
  assert.equal(await currentCoords(bad), null);
});

test("currentCoords：没有插件、或者一直不返回，都当没有定位", async () => {
  assert.equal(await currentCoords(null), null);
  assert.equal(await currentCoords({}), null);

  const hung = plugin({
    getCurrentPosition() {
      return new Promise(() => {});
    },
  });
  assert.equal(await currentCoords(hung, { timeoutMs: 30 }), null);
});
