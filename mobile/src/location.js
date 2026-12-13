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

// 只在用户指向本人当前位置时读取坐标。约会、餐厅等类别本身不需要 GPS。
export function needsLocation(text) {
  const query = String(text || "").trim();
  if (/(?:不要|不用|别|拒绝|关闭).{0,5}定位/.test(query)) return false;
  return /(?:^|[，。！？、\s]|我|我们|这边|这里|找|查|看|在|搜|下|个|家|去|问|推荐|看看|现在|当前位置)(?:附近|周边|周围|这一带)|离我(?:们)?(?:最近|多远|近)|我在哪/.test(query);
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

// Android 可以只给大致位置。本项目始终 request enableHighAccuracy=false，
// 因此已有粗略权限就够用，不弹升级精确定位的权限框。
function hasLocationPermission(status) {
  return status?.location === "granted" || status?.coarseLocation === "granted";
}

async function readPosition(geolocation) {
  if (typeof geolocation.checkPermissions === "function") {
    const checked = await geolocation.checkPermissions();
    if (!hasLocationPermission(checked)) {
      if (checked?.location === "denied") return null;
      if (typeof geolocation.requestPermissions === "function") {
        const asked = await geolocation.requestPermissions();
        if (!hasLocationPermission(asked)) return null;
      }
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
 * - 普通闲聊和泛泛的约会建议不读取坐标或缓存；
 * - 短时间内复用缓存坐标，避免每句话都等 GPS；
 */
export function createLocationResolver({
  cacheMs = 120_000,
  queryTimeoutMs = 10_000,
  now = () => Date.now(),
} = {}) {
  let cache = null;

  async function read(geolocation, text = "") {
    if (!geolocation || typeof geolocation.getCurrentPosition !== "function") return null;
    if (!needsLocation(text)) return null;

    try {
      if (typeof geolocation.checkPermissions === "function") {
        const checked = await geolocation.checkPermissions();
        if (!hasLocationPermission(checked)) {
          if (checked?.location === "denied") {
            cache = null;
            return null;
          }
          const asked = await geolocation.requestPermissions?.();
          if (!hasLocationPermission(asked)) {
            cache = null;
            return null;
          }
        }
      }

      if (cache && now() - cache.at < cacheMs) {
        return cache.coords;
      }

      const timeoutMs = queryTimeoutMs;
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
