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
  if (/(?:不要|不用|别|拒绝|关闭|不想|不允许|禁止|无需|不使用).{0,8}(?:定位|位置|坐标|GPS)/i.test(query)) return false;
  const where = /我(?:们)?(?:现在|目前|当前)?在(?:哪(?:儿|里|个市|个城市|个区|个县|个区县|个地方)?|什么(?:城市|地方|区))(?:[呢啊呀吗嘛？?，。,！!\s]|$)/;
  if (where.test(query) || /^(?:请|请问|帮我|查一下|看看|告诉我|获取|查看)?(?:我的(?:当前|实时|现在的)?位置|我现在的位置|当前位置|定位一下我|定位我|帮我定位)(?:在哪(?:儿|里)?|是什么|一下)?[？?。！!\s]*$/.test(query)) return true;
  return /(?:^|[，。！？、\s]|我|我们|这边|这里|找|查|看|在|搜|下|个|家|去|问|推荐|看看|现在|当前位置)(?:附近|周边|周围|这一带)|离我(?:们)?(?:最近|多远|近)/.test(query);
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
async function locate(geo, timeout, cacheMs, now, cache, highAccuracy = false) {
  const end = Date.now()+timeout;
  const left = () => Math.max(0,end-Date.now());
  let access;
  if (geo.checkPermissions) {
    const status = await withTimeout(geo.checkPermissions(), left());
    access = level(status);
    if (!access) {
      if (status.location === "denied" || !left()) throw new Error("denied");
      access = level(await withTimeout(geo.requestPermissions(),left()));
      if (!access) throw new Error("denied");
    } else if (cache?.access === access && now() >= cache.at && now()-cache.at < cacheMs) return cache;
  }
  if (!left()) throw new Error("timeout");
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
export async function currentCoords(geo,{timeoutMs=10000}={}) {
  try {return (await locate(geo,timeoutMs,0,Date.now,null,true)).coords;} catch {return null;}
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
        const result = await locate(geo, queryTimeoutMs, cacheMs, now, cache);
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
