// 这一轮聊天要带上的手机定位。纯函数，方便用 node --test 直接测。
//
// 真正去问系统（Capacitor Geolocation）的调用留在 App.vue：这里只规定
// 「拿到的位置什么样算数」和「拒绝 / 超时 / 插件抛错时返回 null」。
// 返回 null 不是失败——后端会改用资料里填的城市。

/** 从 Geolocation 的 position 里取出能用的经纬度。范围不对、不是数字、或 (0,0)，都当没有。 */
export function coordsFrom(position) {
  const latitude = position?.coords?.latitude;
  const longitude = position?.coords?.longitude;
  if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) return null;
  if (latitude < -90 || latitude > 90 || longitude < -180 || longitude > 180) return null;
  if (latitude === 0 && longitude === 0) return null;
  return { latitude, longitude };
}

const LOCATION_INTENT_RE =
  /(附近|周边|周围|边上|这带|这一带|哪家|去哪|去哪儿|吃什么|吃啥|喝什么|玩什么|逛什么|约会|餐厅|饭店|火锅|烧烤|日料|川菜|粤菜|咖啡|奶茶|甜品|酒吧|电影|影院|公园|景点|博物馆|散步|打卡|酒店|民宿|停车|路线|怎么走|多远)/;

/** 判断一句话是否可能需要当前位置，用于避免闲聊时突然弹出系统定位框。 */
export function needsLocation(text) {
  return LOCATION_INTENT_RE.test(String(text || ""));
}

function withTimeout(promise, ms) {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("timeout")), ms);
    promise.then(
      (value) => {
        clearTimeout(timer);
        resolve(value);
      },
      (error) => {
        clearTimeout(timer);
        reject(error);
      },
    );
  });
}

/**
 * 读一次当前位置。
 *
 * 已经拒绝过的不再弹窗（再弹也是白弹，还会把发送拖住）。
 * 其余情况先请求权限，再取坐标。任何一步失败、超时，都返回 null。
 */
export async function currentCoords(geolocation, { timeoutMs = 10000 } = {}) {
  if (!geolocation || typeof geolocation.getCurrentPosition !== "function") return null;
  try {
    return await withTimeout(readPosition(geolocation), timeoutMs);
  } catch {
    return null;
  }
}

async function readPosition(geolocation) {
  if (typeof geolocation.checkPermissions === "function") {
    const checked = await geolocation.checkPermissions();
    const state = checked?.location;
    if (state === "denied") return null;
    if (state !== "granted" && typeof geolocation.requestPermissions === "function") {
      const asked = await geolocation.requestPermissions();
      if (asked?.location === "denied") return null;
    }
  }
  const position = await geolocation.getCurrentPosition({
    enableHighAccuracy: false,
    timeout: 8000,
    maximumAge: 60000,
  });
  return coordsFrom(position);
}

/**
 * 聊天发送前用的定位解析器：
 * - 拒绝后直接返回 null，不重复弹窗；
 * - 未授权时只有问附近/约会才弹系统权限框，普通闲聊直接跳过；
 * - 短时间内复用缓存坐标，避免每句话都等 GPS；
 * - 已授权但处于弱 GPS 室内环境时，普通闲聊按短超时快速退回，不拖住对话。
 */
export function createLocationResolver({
  cacheMs = 120_000,
  idleTimeoutMs = 2500,
  queryTimeoutMs = 10_000,
  now = () => Date.now(),
} = {}) {
  let cache = null;

  async function read(geolocation, text = "") {
    if (!geolocation || typeof geolocation.getCurrentPosition !== "function") return null;
    const wantLocation = needsLocation(text);

    try {
      if (typeof geolocation.checkPermissions === "function") {
        const checked = await geolocation.checkPermissions();
        const state = checked?.location;
        if (state === "denied") {
          cache = null;
          return null;
        }
        if (state !== "granted") {
          if (!wantLocation) return null;
          if (typeof geolocation.requestPermissions === "function") {
            const asked = await geolocation.requestPermissions();
            if (asked?.location === "denied") {
              cache = null;
              return null;
            }
          }
        }
      } else if (!wantLocation) {
        return null;
      }

      if (cache && now() - cache.at < cacheMs) {
        return cache.coords;
      }

      const timeoutMs = wantLocation ? queryTimeoutMs : idleTimeoutMs;
      const position = await withTimeout(
        geolocation.getCurrentPosition({
          enableHighAccuracy: false,
          timeout: Math.min(timeoutMs, 8000),
          maximumAge: cacheMs,
        }),
        timeoutMs,
      );
      const coords = coordsFrom(position);
      if (coords) {
        cache = { coords, at: now() };
      }
      return coords;
    } catch {
      return null;
    }
  }

  return { read };
}
