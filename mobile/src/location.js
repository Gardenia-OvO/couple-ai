// 这一轮聊天要带上的手机定位。纯函数，方便用 node --test 直接测。
//
// 真正去问系统（Capacitor Geolocation）的调用留在 App.vue：这里只规定
// 「拿到的位置什么样算数」和「拒绝 / 超时 / 插件抛错时返回 null」。
// 返回 null 不是失败——后端会改用资料里填的城市。

/** 从 Geolocation 的 position 里取出能用的经纬度。范围不对、不是数字，都当没有。 */
export function coordsFrom(position) {
  const latitude = position?.coords?.latitude;
  const longitude = position?.coords?.longitude;
  if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) return null;
  if (latitude < -90 || latitude > 90 || longitude < -180 || longitude > 180) return null;
  return { latitude, longitude };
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
