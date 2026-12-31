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

// 与后端 _nearby_food 保持一致。完整匹配，避免指定异地或闲聊时请求 GPS。
const venueRequest = new RegExp(
  "^(?:请|麻烦|帮我|给我|帮我们|给我们|今晚|今天|中午|晚上|想|能不能|可以|我|我们|要|去|，| )*" +
  "(?:推荐|找|搜|查|看看|去哪儿?|去哪里|在哪儿?|哪里可以|哪里有|哪有|有什么|有哪些|有啥|有没有|喝|吃)" +
  "(?:一下|一|几|两|个|家|点|好吃的|好喝的|适合(?:情侣约会|情侣|约会)的|安静的|不错的|好评的|好点的|值得去的|的|想去|喝|吃|去|找|间|下|杯|些)*" +
  "(咖啡馆|咖啡厅|咖啡店|咖啡|餐厅|餐馆|饭店|火锅店|火锅|烧烤|奶茶店|奶茶|电影院|吃饭的地方|好吃的|美食|吃饭|吃什么|吃啥|甜品店|面馆)" +
  "(?:推荐|吗|呢|吧|啊|呀|比较好|好|合适|怎么样|[？?。！! ])*$"
);
const mealRequest = /^(?:今晚|今天|晚上|中午|午饭|晚饭|晚餐|午餐|早餐|早上|我们|我|想|出去|去|可以|到|要)*(?:吃什么|吃啥|去哪儿?吃(?:饭)?|在哪里吃饭|哪里吃饭|有什么好吃的|想吃饭|吃饭去哪儿?|有什么好吃的推荐)(?:好|呢|呀|啊|[？?。！! ])*$/;
export function implicitLocation(text) {
  const query = String(text || "").trim();
  return query.length <= 120 && (venueRequest.test(query) || mealRequest.test(query));
}

export function needsLocation(text) {
  const query = String(text || "").trim();
  if (/(?:不要|不用|别|拒绝|关闭|不想|不允许|禁止|无需|不使用).{0,8}(?:定位|位置|坐标|GPS)/i.test(query)) return false;
  if (/(?:不|别|禁止|拒绝|关闭|无需|取消|关掉|停用|未授权|未同意)[^。！？]*(?:定位|位置|坐标|GPS)|(?:定位|位置|GPS).{0,6}(?:关闭|禁用|别用|不允许)/i.test(query)) return false;
  if (implicitLocation(query)) return true;
  const where = /我(?:们)?(?:现在|目前|当前)?在(?:哪(?:儿|里|个市|个城市|个区|个县|个区县|个地方)?|什么(?:城市|地方|区))(?:[呢啊呀吗嘛？?，。,！!\s]|$)/;
  if (where.test(query) || /^(?:请|请问|帮我|查一下|看看|告诉我|获取|查看)?(?:我的(?:当前|实时|现在的)?位置|我现在的位置|当前位置|定位一下我|定位我|帮我定位)(?:在哪(?:儿|里)?|是什么|一下)?[？?。！!\s]*$/.test(query)) return true;
  return /(?:^|[，。！？、\s]|我|我们|这边|这里|找|查|看|在|搜|下|个|家|去|问|推荐|看看|现在|当前位置)(?:附近|周边|周围|这一带)|离我(?:们)?(?:最近|多远|近)/.test(query);
}

// Android 撤销授权后插件也可能返回 prompt。只记录曾经授权，不缓存位置或账号。
export function androidLocation(geo, storage) {
  const key = "locationWasGranted";
  function remember(state) {
    if (level(state)) {
      try { storage.setItem(key, "1"); } catch { /* 存储不可用，仍按系统授权处理 */ }
    }
    return state;
  }
  return {
    async checkPermissions() {
      const state = await geo.checkPermissions();
      if (level(state)) return remember(state);
      let revoked = false;
      try { revoked = storage.getItem(key) === "1"; } catch { /* 仅使用插件状态 */ }
      if (revoked || state.location === "prompt-with-rationale") {
        return { location: "denied", coarseLocation: "denied" };
      }
      return state;
    },
    async requestPermissions() { return remember(await geo.requestPermissions()); },
    watchPosition: (...args) => geo.watchPosition(...args),
    clearWatch: options => geo.clearWatch(options),
  };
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

function level(state) {
  return state?.location === "granted" ? "fine" : state?.coarseLocation === "granted" ? "coarse" : null;
}
async function readOnce(geo,options) {
  if (typeof geo.watchPosition !== "function") return withTimeout(geo.getCurrentPosition(options),options.timeout);
  let watch;
  const result=new Promise((resolve,reject)=>{
    watch=Promise.resolve(geo.watchPosition({...options, minimumUpdateInterval:1000,interval:1500},(position,error)=>{
      if (error) reject(error);
      else if (coordsFrom(position) && (!position.timestamp || Date.now()-position.timestamp < Math.max(15000,options.maximumAge))) resolve(position);
    }));
    watch.catch(reject);
  });
  try { return await withTimeout(result,options.timeout); }
  finally { watch?.then(id=>geo.clearWatch({id})).catch(()=>{}); }
}
async function locate(geo, timeout, cacheMs, now, cache, highAccuracy = false, active = () => true) {
  const end = Date.now()+timeout;
  const left = () => Math.max(0,end-Date.now());
  let access;
  if (geo.checkPermissions) {
    const status = await withTimeout(geo.checkPermissions(), left());
    if (!active()) throw new Error("cancelled");
    access = level(status);
    if (!access) {
      if (status.location === "denied" || !left()) throw new Error("denied");
      access = level(await withTimeout(geo.requestPermissions(),left()));
      if (!access) throw new Error("denied");
    } else if (cache?.access === access && now() >= cache.at && now()-cache.at < cacheMs) return cache;
  }
  if (!active() || !left()) throw new Error("timeout");
  const position = await readOnce(geo,{
    enableHighAccuracy: highAccuracy && access === "fine", enableLocationFallback:true,
    timeout:left(), maximumAge:cacheMs
  });
  const coords=coordsFrom(position);
  const at=Number.isFinite(position?.timestamp) ? Math.min(position.timestamp,now()) : now();
  if (!coords || (cacheMs && now()-at >= cacheMs)) throw new Error("invalid");
  return {coords,at,access,accuracy:position.coords.accuracy};
}
export async function diagnose(geo) {
  try {
    const result=await locate(geo,30000,0,Date.now,null,true);
    const accuracy=Number.isFinite(result.accuracy) ? "，估计误差约 "+Math.ceil(result.accuracy)+" 米" : "";
    return "已取得"+(result.access==="coarse"?"大致":"精确")+"位置"+accuracy+"。未上传坐标。";
  } catch(e) {
    if (e.message==="denied" || e.code==="OS-PLUG-GLOC-0003") return "未获得权限，请在应用设置中允许定位。";
    if (e.code==="OS-PLUG-GLOC-0007") return "请打开手机的定位服务后重试。";
    return "未取得位置，请到开阔处再试。"+(e.code||e.message==="timeout" && "定位超时"||"");
  }
}
export async function currentCoords(geo,{timeoutMs=10000, onError}={}) {
  try {return (await locate(geo,timeoutMs,0,Date.now,null,true)).coords;} catch (error) { onError?.(error); return null; }
}
export function createLocationResolver({cacheMs=60000,queryTimeoutMs=10000,now=Date.now}={}) {
  let cache = null;
  let generation = 0;
  return {
    clear() {
      generation++;
      cache = null;
    },
    async read(geo, text = "") {
      if (!needsLocation(text)) return null;
      const request = ++generation;
      try {
        const result = await locate(geo, queryTimeoutMs, cacheMs, now, cache, false, () => request === generation);
        // 退出登录或开始新查询后，丢弃之前仍在等待的定位结果。
        if (request !== generation) return null;
        cache = result;
        return result.coords;
      } catch {
        if (request === generation) cache = null;
        return null;
      }
    },
  };
}
