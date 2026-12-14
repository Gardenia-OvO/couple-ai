// 定位：拒绝、超时、坏坐标都要变成 null，聊天才能继续走资料里的城市。
// 不碰真的 Geolocation，把插件换成一个假对象。

import assert from "node:assert/strict";
import test from "node:test";

import { coordsFrom, createLocationResolver, currentCoords, needsLocation } from "../src/location.js";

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

test("coordsFrom：超出范围、缺字段、不是数字、以及 (0,0)，都当没有", () => {
  assert.equal(coordsFrom({ coords: { latitude: 91, longitude: 120 } }), null);
  assert.equal(coordsFrom({ coords: { latitude: 30, longitude: 181 } }), null);
  assert.equal(coordsFrom({ coords: { latitude: 0, longitude: 0 } }), null);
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

test("needsLocation：约会灵感和指定目的地无需当前位置", () => {
  assert.equal(needsLocation("附近有什么好吃的？"), true);
  assert.equal(needsLocation("周末约会去哪玩"), false);
  assert.equal(needsLocation("早安"), false);
  assert.equal(needsLocation("纪念日还有几天"), false);
});

test("createLocationResolver：未授权时闲聊不弹权限框，问附近才请求授权", async () => {
  const geo = plugin({
    async checkPermissions() {
      geo.calls.push("check");
      return { location: "prompt" };
    },
  });
  const resolver = createLocationResolver();

  // 普通闲聊：不弹 requestPermissions，也不调用 getCurrentPosition
  assert.equal(await resolver.read(geo, "早安"), null);
  assert.deepEqual(geo.calls, []);

  // 问附近去哪：触发权限申请并取坐标
  assert.deepEqual(await resolver.read(geo, "附近有什么餐厅？"), {
    latitude: 30.274085,
    longitude: 120.15507,
  });
  assert.deepEqual(geo.calls, ["check", "request", "get"]);
});

test("createLocationResolver：短时间内复用缓存坐标，过期后再重新获取", async () => {
  let clock = 1000;
  const geo = plugin();
  const resolver = createLocationResolver({ cacheMs: 60_000, now: () => clock });

  await resolver.read(geo, "附近吃什么");
  assert.deepEqual(geo.calls, ["check", "get"]);

  // 30 秒后再次发送：直接命中缓存，不调 getCurrentPosition
  clock += 30_000;
  const second = await resolver.read(geo, "再推荐一家附近的咖啡馆");
  assert.deepEqual(second, { latitude: 30.274085, longitude: 120.15507 });
  assert.deepEqual(geo.calls, ["check", "get", "check"]);

  // 过期后重新取一次
  clock += 60_000;
  await resolver.read(geo, "附近公园");
  assert.deepEqual(geo.calls, ["check", "get", "check", "check", "get"]);
});

test("createLocationResolver：已拒绝后即使命中缓存也立即返回 null", async () => {
  let state = "granted";
  const geo = plugin({
    async checkPermissions() {
      geo.calls.push("check");
      return { location: state };
    },
  });
  const resolver = createLocationResolver({ cacheMs: 60_000 });

  assert.ok(await resolver.read(geo, "附近吃什么"));
  state = "denied";
  assert.equal(await resolver.read(geo, "附近吃什么"), null);
});

test("已授权且有缓存时，异地和闲聊也不附带当前位置", async () => {
  const geo = plugin();
  const resolver = createLocationResolver();
  assert.ok(await resolver.read(geo, "帮我找附近适合约会的餐厅"));
  for (const text of ["今天心情不错", "我喜欢咖啡", "上海外滩附近有什么餐厅",
    "不要定位，找附近公园", "周末想带她出去玩", "厦门集美约会去哪"]) {
    assert.equal(await resolver.read(geo, text), null, text);
  }
  assert.deepEqual(geo.calls, ["check", "get"]);
});

test("附近查询遇到 GPS 挂起仍按超时返回", async () => {
  const geo = plugin({ getCurrentPosition: () => new Promise(() => {}) });
  const resolver = createLocationResolver({ queryTimeoutMs: 25 });
  assert.equal(await resolver.read(geo, "附近咖啡馆"), null);
});
test('GPS 重复回调仅取首个有效值并结束监听', async()=>{
  let calls=[];
  const geo=plugin({watchPosition(options,fn){fn(HERE);fn(HERE);return Promise.resolve("id");},async clearWatch({id}){calls.push(id)}});
  assert.deepEqual(await currentCoords(geo),HERE.coords);
  assert.deepEqual(calls,["id"]);
});

test("Android 只允许大致位置时可定位，而且不要求升级为精确定位", async () => {
  const geo = plugin({
    async checkPermissions() {
      geo.calls.push("check");
      return { location: "denied", coarseLocation: "granted" };
    },
  });
  const resolver = createLocationResolver();
  assert.deepEqual(await resolver.read(geo, "附近咖啡馆"), coordsFrom(HERE));
  assert.deepEqual(await currentCoords(geo), coordsFrom(HERE));
  assert.deepEqual(geo.calls, ["check", "get", "check", "get"]);
});

test("首次授权选择大致位置也会返回坐标，撤销全部权限后清空缓存", async () => {
  let state = { location: "prompt", coarseLocation: "prompt" };
  const geo = plugin({
    async checkPermissions() {
      geo.calls.push("check");
      return state;
    },
    async requestPermissions() {
      geo.calls.push("request");
      state = { location: "denied", coarseLocation: "granted" };
      return state;
    },
  });
  const resolver = createLocationResolver();
  assert.deepEqual(await resolver.read(geo, "附近咖啡馆"), coordsFrom(HERE));
  state = { location: "denied", coarseLocation: "denied" };
  assert.equal(await resolver.read(geo, "附近咖啡馆"), null);
  assert.deepEqual(geo.calls, ["check", "request", "get", "check"]);
});

test("精确权限降为大致权限后不复用精确坐标，也不请求升级", async () => {
  let fine = true;
  const geo = plugin({
    async checkPermissions() {
      return { location: fine ? "granted" : "denied", coarseLocation: "granted" };
    },
    async getCurrentPosition(options) {
      assert.equal(options.enableHighAccuracy, false);
      return fine ? HERE : { coords: { latitude: 30, longitude: 120 } };
    },
  });
  const resolver = createLocationResolver();
  assert.deepEqual(await resolver.read(geo, "附近公园"), HERE.coords);
  fine = false;
  assert.deepEqual(await resolver.read(geo, "附近公园"), { latitude: 30, longitude: 120 });
  assert.deepEqual(geo.calls, []);
});

test("明确拒绝定位时不触发权限或定位请求", async () => {
  const geo = plugin();
  const resolver = createLocationResolver();
  assert.equal(await resolver.read(geo, "不允许使用 GPS，推荐附近公园"), null);
  assert.deepEqual(geo.calls, []);
});

test("退出后丢弃在途定位结果，下次查询重新定位", async () => {
  const resolver = createLocationResolver();
  const geo = plugin();
  const pending = resolver.read(geo, "附近公园");
  resolver.clear();
  assert.equal(await pending, null);
  assert.deepEqual(await resolver.read(geo, "附近公园"), HERE.coords);
  assert.deepEqual(geo.calls, ["check", "get", "check", "get"]);
});

test("明确询问本人的市区才定位，拒绝和其他问题不读取坐标", () => {
  for (const query of ["我现在在哪个城市？", "我在哪个县", "我们目前在哪个区县？"]) {
    assert.equal(needsLocation(query), true, query);
  }
  for (const query of ["不要定位，我在哪个区？", "我在哪个页面改头像？", "她现在在哪个城市？"]) {
    assert.equal(needsLocation(query), false, query);
  }
});

test("网页不需要插件权限接口，每次读取都由浏览器重新确认权限", async () => {
  let count = 0;
  const geo = {
    async getCurrentPosition() {
      if (++count > 1) throw new Error("permission denied");
      return HERE;
    },
  };
  const resolver = createLocationResolver();
  assert.ok(await resolver.read(geo, "附近公园"));
  assert.equal(await resolver.read(geo, "附近公园"), null);
});

test("授权超时后不能继续在后台获取位置", async () => {
  let finish;
  const geo = plugin({ checkPermissions: () => new Promise(resolve => { finish = resolve; }) });
  const resolver = createLocationResolver({ queryTimeoutMs: 20 });
  assert.equal(await resolver.read(geo, "我在哪"), null);
  finish({ location: "granted" });
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(geo.calls, []);
});

test("缓存按设备采样时间过期，清除后会重新读取", async () => {
  let now = 5000;
  const geo = plugin({ async getCurrentPosition() {
    geo.calls.push("get");
    return { ...HERE, timestamp: 4500 };
  } });
  const resolver = createLocationResolver({ cacheMs: 1000, now: () => now });
  assert.ok(await resolver.read(geo, "附近公园"));
  resolver.clear();
  assert.ok(await resolver.read(geo, "附近公园"));
  now += 600;
  assert.equal(await resolver.read(geo, "附近公园"), null);
  assert.deepEqual(geo.calls, ["check", "get", "check", "get", "check", "get"]);
});
