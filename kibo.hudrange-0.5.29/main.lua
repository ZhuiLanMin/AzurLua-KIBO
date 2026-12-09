-- kibo.hudrange 0.5.29
-- 融合：特殊奇波提示距离 / 扫描判定半径 / AOI 可见范围 / 奇波与蛋雷达
-- 0.5.7：特殊奇波坐标改为直接读 m_MainScreenTipsTargets 的 Values（RefreshPosition），
--        不再依赖 m_AllWorldMapUnits（AOI 只保留已加载单位，重启后远处目标会丢）。
-- 0.5.19：interacts.txt 增加第 6 字段 sId（交互配置 id）；新增 items.txt（类型+sId 聚合）
--         与 player.txt（玩家坐标 / 相机朝向），供 GUI 在没有 radar.txt 时自己算距离。
-- 0.5.21：tips-trace.txt 改为「只增不减」的追加语义（旧版每次变化覆盖整个文件，
--         04:00 全图刷新那一瞬的历史会被下一帧冲掉）。每行一个采样时刻：
--         ts=<unix秒.毫秒>\tclk=<本地HH:MM:SS.mmm>\tmap=<sceneId>\tacct=<playerId>
--         \tplayer=<x>,<z>,<y>\tn=<tips数>\ttips=<id>@<x>,<z>#<字段>=<值>;...
--         每个 tip dump 出 Key、WorldMapId、State、EntityId、RefreshPosition 以及
--         该类型 g.fields 能枚举到的全部非静态标量字段（结构体只打类型名）。
--         另写 tips-latest.txt（最后一行快照）供雷达/GUI 读取；targets.txt 不变。
-- 0.5.22：放开 scan_m / aoi_pct 的硬上限，改为可配置软上限 + 告警：
--         scan_m 上限 20000 米、aoi_pct 上限 2000%（20 倍）；
--         越界只 clamp 并 ctx.log，不再静默截断；写入时记录设置前后的值，
--         on_stop 仍用首次生效前的 scan_orig / aoi_orig 还原。
-- 0.5.23：units / scan_eggs 的枚举上限 3000 / 6000 → 20000，触顶打日志；
--         units.txt 改用滚动哈希 + 计数做变更检测，只有 id 集合真变了才
--         table.concat（20000 行约 140KB，避免每 5 秒一次大分配拖主线程）。
-- 0.5.24：新增 hud_m（HUD 图标/提示显示距离，默认 100 米，0=不修改）。
--         不再只在原值 >1e10 时兜底：配置给出 >0 就无条件写 hud_m²，并记录
--         原始值快照供 on_stop 还原；软上限 5000 米，越界告警 + clamp。
-- 0.5.25：新增 scan_once 一键建库：配置置 1 后把 AOI 临时放大到 20.0，
--         等 20 秒让流式加载完成，收集 ObjectType==31 的蛋，写 scan-progress.txt /
--         scan-eggs.txt / scan-done.txt，随后把 AOI 还原到 arm 时记录的原值。
--         中断（on_stop）也会还原。沙箱读不了 eggs.json，蛋的增量由 scan-eggs.txt 给出。
-- 0.5.26：蛋记忆长期封存：切图/传送不再清空 egg_mem，键改为 acct|map|x,z，
--         只有「minD<10 且从当前帧消失」才删单条；一键建库开始时清空本图记忆重新建档。
-- 0.5.27：radar.ps1 显示规则调整（奇波当帧+记忆合并、>5 只折叠为总数+最近 4 只）；
--         main.lua 逻辑未变，仅同步版本号。
-- 0.5.28：radar.ps1 悬浮窗高度自适应 + 拖动 + 右键菜单；main.lua 逻辑未变，仅同步版本号。
-- 0.5.29：扫描建库支持游戏内热键 scan_key（默认 120=F9；0=禁用）：
--         在 on_tick 做上升沿检测，与配置 scan_once=1 共用同一状态机启动函数；
--         扫描进行中重复按会被忽略。
-- 1.0.2：过滤 m_MainScreenTipsTargets 里的「幽灵目标」：
--         04:00 全图刷新时服务器按刷新槽位下发目标，客户端在生成实体前先写一条
--         tip（RefreshPosition 是配置刷新点），若该槽位生成失败则 1~2 帧后移除。
--         旧版每 0.25 秒枚举一次，正好撞上就写进 targets.txt，GUI 再当真实奇波
--         写进 known.json，地图上于是出现「根本不存在」的点位（且 minD 很大时
--         永远不会被 known 的 minD<50 规则清掉）。
--         现在只认连续 TIPS_MIN_FRAMES 次采样都出现在 tips 里的 id，并按账号 /
--         场景切换清空计数。真实条目在 tips 里会持续几十秒到几分钟，幽灵只活 1 帧。
-- 1.0.1：扫描文件加 scan_id（scan-progress / scan-eggs 首行注释 / scan-done），
--         GUI 用它严格关联「本次点击 → 本次完成」，旧文件无 scan_id 仍走 finished_at+ok。
-- 1.0.1：游戏参数事务化：读不到原值就不改（不再用 1.0 / 100.0 / 1225 猜测值兜底），
--         写入后读回验证；还原同样读回验证，失败保留 touched 由 on_tick 每秒限频重试；
--         on_stop 逐项独立 pcall，任何一项失败都不影响后面的参数还原。
-- 版本号约定：临时/修复版本一律 1.0.1；只有再次确认满足上线条件、正式封包时才升号。
-- 1.0.2 是**第二次**正式封包：第一次 1.0.2 被外部评估判定不满足上线要求而作废，
-- 修复扫描完整性、周期边界、心跳判活、参数事务化等问题后，经实机确认再封。
-- 所有改动都记录原值，模组停用 / 卸载 / 游戏退出时自动还原。
-- 1.0.2（重新构建）：本轮修复在 1.0.2 基础上做（GUI / 服务端：任意安装路径探测、
--         错误码落地、记忆库误报、乱码），Lua 逻辑未改，具体构建用 RELEASE-MANIFEST 的 buildId 区分。

local mod={manages_status=true}
local VER='1.0.4'

local worldType
local applied=false
local records={}
local elapsed=0
local radar_elapsed=0
local last_radar=''
local dbg=0
local egg_dbg_done=false
local egg_total=0
local egg_sample=''
local last_egg_total=-1
local egg_mem={}
local clock=0
local kibo_tick_t=-30
local kibo_count=0
local scan_mgr,scan_orig
local aoi_type,aoi_orig

local function key_of(g,obj)
  local ok,h=pcall(g.invoke,obj,'GetHashCode',{})
  if ok and type(h)=='number' then return h end
  return tostring(obj)
end

local function range_sq(ctx)
  local meters=ctx.setting('range_m',5000)
  if type(meters)~='number' or meters<50 then meters=5000 end
  if meters>50000 then meters=50000 end
  return meters*meters,meters
end

-- ===== 游戏参数事务化 =====
-- 旧版缺陷：AOI 原值读不到就用 1.0、scan range 用 100.0、HUD² 用 1225 兜底，
-- 等于「没保存成功也照改」；恢复只 pcall 不看返回值，失败一次就永远没机会还原。
-- 现在统一三条规则：
--   ① 读不到原值 → 跳过修改，绝不写猜测值；
--   ② 写入后立刻读回比对，不一致 → warning + 保留原值快照（on_stop 仍会尝试还原）；
--   ③ 恢复后再次读回，只有等于原值才算成功；失败保留 touched，由 on_tick 限频重试。
-- 只用小函数，不做 class；read_fn 无参，write_fn 收一个值。
local PARAM_EPS=1e-6
local PARAM_REL=1e-5   -- 大数值（HUD 平方距离）走相对误差，避免 float32 舍入误报
local param_warn_last={}

local function param_warn(ctx,label,msg)
  if param_warn_last[label]==msg then return end
  param_warn_last[label]=msg
  ctx.log(msg)
end

local function param_read(read_fn)
  local ok,v=pcall(read_fn)
  if not ok then return nil,'读取异常 '..tostring(v) end
  if type(v)~='number' then return nil,'读到的不是数字（'..type(v)..'）' end
  return v
end

local function param_close(a,b)
  if type(a)~='number' or type(b)~='number' then return false end
  local d=math.abs(a-b)
  if d<=PARAM_EPS then return true end
  local scale=math.max(math.abs(a),math.abs(b))
  return scale>0 and d<=scale*PARAM_REL
end

-- 记录「我们实际写进去的值」。还原前先看当前值还是不是它，
-- 不是就说明期间有别的 mod 改过，此时写回 orig 会覆盖别人的修改。
local param_applied={}
-- 终态冲突表：一旦确认「当前值不是我们写的」，就记在这里，之后任何重试都不许写回。
-- 旧实现只把 param_applied[label] 置 nil 就返回 false，重试时没有比较基准，
-- 第二次会直接把 orig 写回去 —— 正好覆盖其他 mod 的修改。
local param_conflict={}
-- 「曾经尝试写、但没能通过读回验证」的目标值。只在恢复阶段当冲突基准用：
-- 没有它时，写入半成功 + 读回恰好失败的分支会让 restore 直接把 orig 写回去，
-- 可能覆盖第三方 mod 在这期间的修改（第三方评估 P2-2）。
local param_attempted={}

-- 写参数并读回验证。orig=nil 表示还没保存原值，现场读一次。
-- 返回：原值快照（读不到为 nil）、写入是否验证通过、读回值
local function param_apply(ctx,label,read_fn,write_fn,target,orig)
  if orig==nil then
    local v,err=param_read(read_fn)
    if v==nil then
      param_warn(ctx,label,label..': 原值'..err..'，跳过修改')
      return nil,false,nil
    end
    orig=v
  end
  local okw,werr=pcall(write_fn,target)
  if not okw then
    param_attempted[label]=target
    param_warn(ctx,label,string.format('%s: 写入 %.3f 抛异常（%s），保留原值 %.3f 待还原',
      label,target,tostring(werr),orig))
    return orig,false,nil
  end
  local back,berr=param_read(read_fn)
  if back==nil or not param_close(back,target) then
    param_attempted[label]=target
    param_warn(ctx,label,string.format('%s: 写入后读回 %s != 目标 %.3f（%s），保留原值 %.3f 待还原',
      label,back and string.format('%.3f',back) or '?',target,berr or '值不一致',orig))
    return orig,false,back
  end
  param_warn_last[label]=nil
  param_attempted[label]=nil
  param_applied[label]=back     -- 记住我们写进去的值
  return orig,true,back
end

-- 恢复并读回验证。orig=nil 时绝不写猜测值（返回 false，由调用方决定是否提示）。
-- 返回值四种：
--   true       已还原并通过读回验证
--   false      可重试的失败（写入异常 / 读回不一致）
--   'conflict' 终态：当前值已不是我们写入的（其他 mod 改过），禁止任何后续写回
--   'unknown'  当前值读不到：不知道是否被第三方改过，所以本轮一律不写，留给重试
-- 第四种是复审 P1-1：旧实现在 cur==nil 时既不判冲突也不返回，会直接写回原值 ——
-- 「读取失败」被当成了「值没被改」，正好是安全承诺的反面。
local function param_restore(ctx,label,read_fn,write_fn,orig,applied)
  if orig==nil then return false end
  if param_conflict[label] then return 'conflict' end
  if applied==nil then applied=param_applied[label] end
  if applied~=nil then
    local cur,cerr=param_read(read_fn)
    if cur==nil then
      param_warn(ctx,label,string.format(
        '%s: 当前值未知（%s），无法确认是否被其他 mod 改动，本轮不写回',label,tostring(cerr)))
      return 'unknown'
    end
    if not param_close(cur,applied) then
      param_conflict[label]={cur=cur,applied=applied,at=clock}
      param_warn(ctx,label,string.format(
        '%s: 当前值 %.3f 已不是我们写入的 %.3f（可能被其他 mod 改动），记为终态冲突、不再重试',
        label,cur,applied))
      return 'conflict'
    end
  else
    -- 没验证通过的应用：只有「当前值仍是我们尝试写入的目标」或「仍是原值」才允许恢复。
    -- 其余情况说明第三方改过，进入终态冲突、不覆盖。
    local attempted=param_attempted[label]
    if attempted~=nil then
      local cur,cerr=param_read(read_fn)
      if cur==nil then
        param_warn(ctx,label,string.format(
          '%s: 当前值未知（%s），无法确认是否被其他 mod 改动，本轮不写回',label,tostring(cerr)))
        return 'unknown'
      end
      if not param_close(cur,attempted) and not param_close(cur,orig) then
        param_conflict[label]={cur=cur,attempted=attempted,at=clock}
        param_warn(ctx,label,string.format(
          '%s: 当前值 %.3f 既不是原值 %.3f 也不是我们尝试写入的 %.3f，记为终态冲突、不覆盖',
          label,cur,orig,attempted))
        return 'conflict'
      end
    end
  end
  local okw,werr=pcall(write_fn,orig)
  local back,berr=param_read(read_fn)
  if okw and back~=nil and param_close(back,orig) then
    param_warn_last[label]=nil
    param_applied[label]=nil
    param_attempted[label]=nil
    return true
  end
  param_warn(ctx,label,string.format('%s: 还原失败（写入%s，读回%s，目标 %.3f）',
    label,okw and '成功' or ('异常 '..tostring(werr)),back and string.format('%.3f',back) or '?',orig))
  return false
end

-- hud_m 软上限（0.5.24）：HUD 图标/提示（宝箱、解谜）的显示距离，默认 100 米。
-- 0 = 不修改（沿用游戏自带值）；>0 无条件覆盖为 hud_m²，不再要求原值 >1e10。
local HUD_M_MAX=5000
local last_hud_log=''
local last_hud_clamp=nil

local function apply_hud(g,ctx)
  local ok,m=pcall(g.invoke,worldType,'get_SpecialMonsterHudManager',{})
  if not ok or not m then return nil end
  local sq,meters=range_sq(ctx)
  local k=key_of(g,m)
  local rec=records[k]
  if not rec then
    -- 原值只留「真读到的值」；读不到就留 nil，下面跳过修改。
    -- 旧版用 1225 兜底，等于没保存成功也照改，on_stop 还会把 1225 写回去。
    rec={obj=m,key=k,outer=nil,hud=nil}
    records[k]=rec
  end
  local outer_read=function() return g.get(m,'m_MainScreenOuterDistanceSqr') end
  local outer_write=function(v) return g.set(m,'m_MainScreenOuterDistanceSqr',v) end
  if not param_close(param_read(outer_read),sq) then
    local orig=param_apply(ctx,'HUD外部距离#'..tostring(k),outer_read,outer_write,sq,rec.outer)
    if orig then rec.outer=orig end
  end
  -- HUD 提示距离：配置显式给出（>0）就无条件写 hud_m²；<=0 表示不修改
  local hud_m=ctx.setting('hud_m',0)
  if type(hud_m)~='number' then hud_m=100 end
  hud_m=math.floor(hud_m)
  if hud_m>HUD_M_MAX then
    if last_hud_clamp~=hud_m then
      last_hud_clamp=hud_m
      ctx.log(string.format('hud_m=%d 超过软上限 %d 米，已 clamp 到 %d 米',hud_m,HUD_M_MAX,HUD_M_MAX))
    end
    hud_m=HUD_M_MAX
  end
  if hud_m<=0 then return meters,nil end
  local hud_sq=hud_m*hud_m
  local hud_read=function() return g.get(m,'m_MainScreenHudDistanceSqr') end
  local hud_write=function(v) return g.set(m,'m_MainScreenHudDistanceSqr',v) end
  local orig2,okw2=param_apply(ctx,'HUD提示距离#'..tostring(k),hud_read,hud_write,hud_sq,rec.hud)
  if orig2 then rec.hud=orig2 end
  local msg=string.format('HUD 提示距离: %s -> %.0f（hud_m=%d 米，写入%s）',
    rec.hud and string.format('%.0f',rec.hud) or '?',hud_sq,hud_m,okw2 and '成功' or '失败/未验证')
  if msg~=last_hud_log then last_hud_log=msg; ctx.log(msg) end
  return meters,hud_m
end

local function write_scan_range(g,ctx,m)
  local ok,data=pcall(g.get,scan_mgr,'m_DefaultScanData')
  if not ok or not data then return false end
  -- range 原值读不到就不写；写入后读回验证
  local read=function() return g.get(data,'range') end
  local write=function(v) return g.set(data,'range',v) end
  local orig,okw=param_apply(ctx,'扫描范围',read,write,m,scan_orig)
  if orig then scan_orig=orig end
  if not okw then return false end
  local ok2=pcall(g.set,scan_mgr,'m_DefaultScanData',data)
  return ok2 and true or false
end

-- scan_m 软上限（0.5.22）：允许到 20000 米，超过只告警 + clamp，不静默截断。
-- 日志只在「请求值 / 实际值」变化时打一行，避免每 0.4 秒刷屏。
local SCAN_M_MAX=20000
local last_scan_log=''
local last_scan_clamp=nil

local function apply_scan(g,ctx)
  local m=ctx.setting('scan_m',0)
  if type(m)~='number' or m<=0 then return nil end
  m=math.floor(m)   -- 手改 ini 可能出现 800.5，向下取整避免 %d 报错
  if m<=0 then return nil end
  if m>SCAN_M_MAX then
    if last_scan_clamp~=m then
      last_scan_clamp=m
      ctx.log(string.format('scan_m=%s 超过软上限 %d 米，已 clamp 到 %d 米',tostring(m),SCAN_M_MAX,SCAN_M_MAX))
    end
    m=SCAN_M_MAX
  end
  if not scan_mgr then
    local ok,mgr=pcall(g.invoke,worldType,'get_ScanMgr',{})
    if not ok or not mgr then return nil end
    scan_mgr=mgr
  end
  local o,cur=pcall(g.invoke,scan_mgr,'GetEffectiveScanRange',{})
  if o and type(cur)=='number' and math.abs(cur-m)<0.5 then
    local msg=string.format('扫描范围: 请求 %d 米，实际 %.1f 米',m,cur)
    if msg~=last_scan_log then last_scan_log=msg; ctx.log(msg) end
    return m
  end
  if write_scan_range(g,ctx,m) then
    local ok2,after=pcall(g.invoke,scan_mgr,'GetEffectiveScanRange',{})
    if not ok2 or type(after)~='number' then after=m end
    local msg=string.format('扫描范围: 请求 %d 米，实际 %.1f 米（已写入）',m,after)
    if msg~=last_scan_log then last_scan_log=msg; ctx.log(msg) end
    return m
  end
  return nil
end

-- aoi_pct 软上限（0.5.22）：允许到 2000%（20 倍），超过只告警 + clamp。
-- 记录设置前后的 s_AOIRangeScale，方便判断「设太大导致卡顿」时回滚。
local AOI_PCT_MAX=2000
local last_aoi_log=''
local last_aoi_clamp=nil

local function apply_aoi(g,ctx)
  local pct=ctx.setting('aoi_pct',100)
  if type(pct)~='number' or pct<=100 then return nil end
  pct=math.floor(pct)   -- 手改 ini 可能出现 800.5，向下取整避免 %d 报错
  if pct<=100 then return nil end
  if pct>AOI_PCT_MAX then
    local raw=pct
    pct=AOI_PCT_MAX
    local msg=string.format('aoi_pct=%s 超过软上限 %d%%，已 clamp 到 %d%%',tostring(raw),AOI_PCT_MAX,AOI_PCT_MAX)
    if last_aoi_clamp~=raw then last_aoi_clamp=raw; ctx.log(msg) end
  end
  if not aoi_type then
    aoi_type=g.find('Lens.Gameplay.Modules.Azur','WorldAOIMgr')
    if not aoi_type then return nil end
  end
  -- 必须真读到原值才改；读不到就跳过（不再静默写入）
  local read=function() return g.get(aoi_type,'s_AOIRangeScale') end
  local write=function(v) return g.set(aoi_type,'s_AOIRangeScale',v) end
  local before,berr=param_read(read)
  if before==nil then
    param_warn(ctx,'AOI缩放','AOI 缩放（s_AOIRangeScale）原值'..(berr or '读取失败')..'，跳过修改')
    return nil
  end
  if aoi_orig==nil then aoi_orig=before end  -- 首次成功读到的值 = 游戏原值，on_stop 用它还原
  local _,okw=param_apply(ctx,'AOI缩放',read,write,pct/100,aoi_orig)
  local msg=string.format('AOI 缩放: %s -> %.2f（aoi_pct=%d%%，写入%s）',
    before and string.format('%.2f',before) or '?',pct/100,pct,okw and '成功' or '失败/未验证')
  if msg~=last_aoi_log then last_aoi_log=msg; ctx.log(msg) end
  return pct
end

-- ===== 雷达 =====
-- 绝对方位：+Z=北，+X=东（与相机朝向无关，避免镜头旋转延迟）
local function dirword(ang)
  local a=ang%360
  if a<0 then a=a+360 end
  if a>=337.5 or a<22.5 then return '北' end
  if a<67.5 then return '东北' end
  if a<112.5 then return '东' end
  if a<157.5 then return '东南' end
  if a<202.5 then return '南' end
  if a<247.5 then return '西南' end
  if a<292.5 then return '西' end
  return '西北'
end

local function vec3(g,h)
  if not h then return nil end
  local okx,x=pcall(g.get,h,'x')
  local okz,z=pcall(g.get,h,'z')
  local oky,y=pcall(g.get,h,'y')
  if not (okx and okz) then return nil end
  return x,(oky and y or 0),z
end

local function base_frame(g,wt)
  local a=g.get(wt,'<AOI>k__BackingField')
  local snap=a and g.get(a,'m_CameraViewSnapshot')
  local d0=snap and g.get(snap,'m_Data0')
  local px,py,pz
  -- 距离基准改为主控角色（游戏内提示用的就是角色距离）
  local pm=g.get(wt,'<playerMgr>k__BackingField')
  local pu=pm and g.get(pm,'<myPlayerUnit>k__BackingField')
  local pd=pu and g.get(pu,'<playerData>k__BackingField')
  local md=pd and g.get(pd,'mapData')
  local pp=md and g.get(md,'m_PlayerPosition')
  if pp then px,py,pz=vec3(g,pp) end
  if not px and d0 then px,py,pz=vec3(g,g.get(d0,'camPos')) end
  if not px and a then px,py,pz=vec3(g,g.get(a,'m_ProbePos')) end
  if not px then return nil end
  local fx,fz=0,1
  if d0 then
    local x,_,z=vec3(g,g.get(d0,'camForward'))
    if x and z then
      local len=math.sqrt(x*x+z*z)
      if len>0.0001 then fx,fz=x/len,z/len end
    end
  end
  return a,px,py or 0,pz,fx,fz
end

local function rel(px,pz,fx,fz,x,z)
  local dx,dz=x-px,z-pz
  local dist=math.sqrt(dx*dx+dz*dz)
  -- 绝对方位角：0=北(+Z)，90=东(+X)
  local ang=math.deg(math.atan(dx,dz))
  return dist, ang
end

-- 高频 tips 追踪：登录 / 切图后每 0.1 秒采样一次，记录目标集合的每次变化。
-- 目的：抓住"偶尔登录直接闪全图"那一瞬间的完整批次，作为服务器推送的直接证据。
--
-- 0.5.21：改成「只增不减」的追加日志。
--   AzurLua 0.2.x 只给 ctx.write_state（host 端 atomic_write，每次覆盖整文件），
--   沙箱里没有 io/os，也没有读文件的 ctx API，所以真正的 append 做不到。
--   这里的等价做法：把整段日志留在内存 trace 里，每次变化写「内存历史 + 新行」，
--   文件只增不减、旧行永不被覆盖；超过字节上限才从头丢最旧的行（并留 4MB 余量）。
--   tips-trace.txt   = 累积日志（一行一个变化时刻，制表符分隔）
--   tips-latest.txt  = 最后一行快照（给雷达 / GUI 这类只要最新帧的读方）
--   targets.txt      = 原雷达快照，保持原样不动
--   on_stop 另存 tips-trace-<unix>.log，避免 mod 重载后新会话覆盖旧内容。
local trace={}
local trace_sig=''
local trace_acc=0
local trace_bytes=0
local TRACE_MAX_BYTES=2500000   -- write_state 单次硬上限 4MB，留余量
local TRACE_MAX_TIPS=600        -- 全图刷新一次几百只，旧版 64 会截断
local TRACE_DUMP_MAX=256        -- 全字段 dump 的 tip 数上限（护住 100ms 回调预算）
local trace_fields=nil          -- 字段表缓存：tips 类型固定，枚举一次即可
local acct,mapid                -- 提前声明，trace / write_targets / update_radar 共用
local map_switch_at=nil         -- 切图时刻：tips 可能仍是上一张图的，2 秒内不写 targets

-- 会话 / 刷新周期标识。
-- 目的：给所有实时数据一个「身份」，让 GUI / 地图能判断「这份数据是不是
-- 当前这次游戏会话、当前这个刷新周期的」。
local SESSION_ID=nil            -- mod 每加载一次换一个
local CYCLE_ID=nil              -- 世界刷新周期 yyyymmdd（04:00 边界，见 today_str）
local CYCLE_DAY=nil             -- CYCLE_ID 依赖的日期串，变了才换周期
local CYCLE_PENDING=nil         -- 候选新周期：日期变了但还没拿到 game 侧确认
local CYCLE_PENDING_AT=0        -- 候选开始时刻
local CYCLE_PENDING_HITS=0      -- 已命中几次「没见过的新 state=0 目标」
local CYCLE_SEEN={}             -- 当前周期见过的目标 id，用来识别「没见过的新目标」
local beat_at=0                 -- heartbeat 上次写入的 clock
local BEAT_INTERVAL=2.0         -- 心跳间隔（秒）

-- 标量转字符串：数字 / 布尔 / 字符串直接打，结构体只打类型名
local function sval(v)
  if v==nil then return nil end
  local t=type(v)
  if t=='number' then
    if v~=v then return 'nan' end
    if v==math.huge then return 'inf' end
    if v==-math.huge then return '-inf' end
    if math.type(v)=='integer' then return string.format('%d',v) end
    if v==math.floor(v) and math.abs(v)<1e15 then return string.format('%d',v) end
    return string.format('%.4f',v)
  elseif t=='boolean' then
    return v and 'true' or 'false'
  elseif t=='string' then
    local s=v:gsub('[%c;#=\t]','_')
    if #s>48 then s=s:sub(1,48)..'..' end
    return s
  end
  return '<'..tostring(v)..'>'
end

local function tget(g,obj,field)
  if obj==nil then return nil end
  local ok,v=pcall(g.get,obj,field)
  if ok then return v end
  return nil
end

-- 字段表：non-static 字段名 + 类型名，只枚举一次（同类型所有 tip 共享）
local function trace_field_list(g,v)
  if trace_fields then return trace_fields end
  local ok,list=pcall(g.fields,v)
  if not ok or type(list)~='table' then return nil end
  local out={}
  for _,f in ipairs(list) do
    if type(f)=='table' and type(f['name'])=='string' and f['static']~=true then
      out[#out+1]={name=f['name'],typ=tostring(f['type'] or '')}
    end
  end
  if #out>0 then trace_fields=out end
  return trace_fields
end

-- 一个 tip 的字段串：<id>@<x>,<z>#wmid=..#state=..#eid=..#<其它字段>=..
local function tip_entry(g,v,kid,dump)
  local x,z
  local okp,rp=pcall(g.get,v,'RefreshPosition')
  if okp and rp then
    local okx,x0=pcall(g.get,rp,'x')
    local okz,z0=pcall(g.get,rp,'z')
    if okx then x=x0 end
    if okz then z=z0 end
  end
  local wmid=tget(g,v,'WorldMapId')
  local id=kid or tonumber(wmid)
  local e=tostring(id or '?')..'@'..(sval(x) or '?')..','..(sval(z) or '?')
  local used={}
  local function add(k,val)
    local s=sval(val)
    if s~=nil then e=e..'#'..k..'='..s;used[k]=true end
  end
  add('wmid',wmid or kid)
  add('state',tget(g,v,'State'))
  add('eid',tget(g,v,'EntityId'))
  if dump then
    local fl=trace_field_list(g,v)
    if fl then
      for _,f in ipairs(fl) do
        local nm=f.name
        if not used[nm] and nm~='WorldMapId' and nm~='State' and nm~='EntityId' then
          local ok,val=pcall(g.get,v,nm)
          if ok and val~=nil then add(nm,val) end
        end
      end
    end
  end
  return e
end

-- 墙钟：优先 System.DateTime（毫秒精度 unix 时间 + 本地 HH:MM:SS.mmm）；
-- il2cpp 元数据里没有 System.DateTime 就退回会话毫秒（clk=+ms），只探测一次。
local wall_state=0
local wall_type=nil
local function wall_now(g)
  if wall_state<0 then return nil,nil end
  if wall_state==0 then
    wall_state=-1
    local okc,c=pcall(g.find,'System','DateTime')
    if okc and c then
      local ok,t=pcall(g.invoke,c,'get_UtcNow',{})
      if ok and t then
        local okt,ticks=pcall(g.invoke,t,'get_Ticks',{})
        if okt and type(ticks)=='number' then wall_type=c;wall_state=1 end
      end
    end
    if wall_state<0 then return nil,nil end
  end
  local unix_ms,clk
  local uok,u=pcall(g.invoke,wall_type,'get_UtcNow',{})
  if uok and u then
    local o,t=pcall(g.invoke,u,'get_Ticks',{})
    if o and type(t)=='number' then unix_ms=t/10000-62135596800000 end
  end
  local luk,l=pcall(g.invoke,wall_type,'get_Now',{})
  if luk and l then
    local o,t=pcall(g.invoke,l,'get_Ticks',{})
    if o and type(t)=='number' then
      local ms=t%864000000000/10000
      local hh=math.floor(ms/3600000);ms=ms-hh*3600000
      local mi=math.floor(ms/60000);ms=ms-mi*60000
      local ss=math.floor(ms/1000);ms=ms-ss*1000
      clk=string.format('%02d:%02d:%02d.%03d',hh,mi,ss,math.floor(ms))
    end
  end
  return unix_ms,clk
end

-- 会话 id。优先用游戏墙钟（wall_now），os.time / math.random 在沙箱里
-- 可能被裁掉（实测 os.time 恒为 0、os.date 不可用），所以都放 pcall 兜底。
local function new_session_id(g)
  local sec=nil
  local okw,u=pcall(wall_now,g)
  if okw and type(u)=='number' and u>0 then sec=math.floor(u/1000) end
  if not sec then
    local oko,v=pcall(function() return os.time() end)
    if oko and type(v)=='number' and v>0 then sec=v end
  end
  if not sec then sec=math.floor(clock) end
  local r=nil
  local okr,rv=pcall(math.random,1000,9999)
  if okr and type(rv)=='number' then r=rv end
  if not r then r=1000+(math.floor(clock*1000)%9000) end
  return tostring(sec)..'-'..tostring(r)
end

-- unix 秒 → yyyymmdd（Howard Hinnant 的 civil_from_days，不依赖 os.date）。
local function ymd_from_unix(sec)
  local days=math.floor(sec/86400)
  local z=days+719468
  local era=math.floor(z/146097)
  local doe=z-era*146097
  local yoe=math.floor((doe-math.floor(doe/1460)+math.floor(doe/36524)-math.floor(doe/146096))/365)
  local y=yoe+era*400
  local doy=doe-(365*yoe+math.floor(yoe/4)-math.floor(yoe/100))
  local mp=math.floor((5*doy+2)/153)
  local d=doy-math.floor((153*mp+2)/5)+1
  local m=mp+(mp<10 and 3 or -9)
  if m<=2 then y=y+1 end
  return string.format('%04d%02d%02d',y,m,d)
end

-- 墙钟日期（yyyymmdd）。游戏时间不可用时退回按 clock 天数分桶，
-- 至少保证「同一次会话内不会来回跳」。
--
-- 世界刷新发生在 04:00（UTC+8），不是自然日 00:00。周期日桶必须
-- 把本地时间先减 4 小时再取日期，否则 00:10 就会切周期（比真实刷新早 3h50m），
-- 而 00:00-04:00 冷启动又会整天沿用前一天的周期。
local function today_str(g)
  local okw,u=pcall(wall_now,g)
  if okw and type(u)=='number' and u>0 then
    return ymd_from_unix(math.floor(u/1000)+8*3600-4*3600)
  end
  -- 降级不再用「运行环境本地自然日」冒充 UTC+8 04:00 周期：
  -- 本地时区可能是 UTC+8 以外的设置，也可能被用户改过。
  -- 拿不到游戏 UtcNow 就返回 nil，由上层按「周期未知」处理（宁可不知道，不要猜错）。
  return nil
end

local function cycle_tick(ctx,g)
  local d=today_str(g)
  if d==nil then return end     -- 时间来源不可信：保持现状，周期先按未知处理
  if CYCLE_DAY==nil then
    CYCLE_DAY=d; CYCLE_ID=d; CYCLE_PENDING=nil; CYCLE_PENDING_HITS=0
    ctx.log('session='..tostring(SESSION_ID)..' cycle='..CYCLE_ID)
    return
  end
  if d==CYCLE_DAY then
    -- 日期没变：撤销候选（防止白天短暂误判后又回退）
    if CYCLE_PENDING then CYCLE_PENDING=nil; CYCLE_PENDING_HITS=0 end
    return
  end
  -- 日期变了：不立刻切，先挂起。设计稿 §2.2 要求「5 分钟内 tips 出现 >=2 个
  -- 此前没见过的 state=0 目标」才确认，避免仅凭本机时钟误判世界已重置。
  if CYCLE_PENDING~=d then
    CYCLE_PENDING=d; CYCLE_PENDING_AT=clock; CYCLE_PENDING_HITS=0
    ctx.log('cycle pending -> '..d..'（等 tips 新目标确认）')
    return
  end
  -- 兜底：世界刷新的**真实时刻由服务器下发**，客户端本地时钟干涉不了（改系统时间也没用）。
  -- 本地 04:00 只是经验值，服务器可能晚十几分钟甚至更久。
  -- 正常路径：刷新后 tips 会出现新的 state=0 目标，几十秒内就被 cycle_observe 确认；
  -- 只有整天不进图 / 挂机不产生 tips 时才会走到这里，所以宽限放到 1 小时，
  -- 避免"服务器下发比本地 04:00 晚一点"被我们提前切周期。
  if clock-CYCLE_PENDING_AT>3600 then
    CYCLE_DAY=d; CYCLE_ID=d; CYCLE_PENDING=nil; CYCLE_PENDING_HITS=0
    CYCLE_SEEN={}
    ctx.log('world cycle -> '..CYCLE_ID..'（1 小时无 game 侧确认，按本地日期兜底）')
  end
end

-- 用 tips 里的 state=0 新目标确认周期切换。
-- 正常周期下只记录见过的 id；候选期里统计「没见过 + state==0」的命中次数。
local function cycle_observe(ctx,spec)
  if not spec then return end
  if CYCLE_PENDING==nil then
    for _,s in ipairs(spec) do
      if s.id then CYCLE_SEEN[s.id]=true end
    end
    return
  end
  for _,s in ipairs(spec) do
    if s.id and not CYCLE_SEEN[s.id] and s.state==0 then
      CYCLE_SEEN[s.id]=true
      CYCLE_PENDING_HITS=CYCLE_PENDING_HITS+1
      if CYCLE_PENDING_HITS>=2 then
        CYCLE_DAY=CYCLE_PENDING; CYCLE_ID=CYCLE_PENDING
        CYCLE_PENDING=nil; CYCLE_PENDING_HITS=0
        CYCLE_SEEN={}
        ctx.log('world cycle -> '..CYCLE_ID..'（tips 新目标确认）')
        return
      end
    elseif s.id then
      CYCLE_SEEN[s.id]=true
    end
  end
end

-- 给动态文件加机读头行。body 不含头部，去重时用 body 比较：
-- 否则每帧都带新的 #updated，会导致「内容一直变、每帧写盘」。
local function with_meta(body,g,extra)
  local rows={}
  if SESSION_ID then rows[#rows+1]='#session='..SESSION_ID end
  if CYCLE_ID then rows[#rows+1]='#cycle='..CYCLE_ID end
  -- 2.0：账号 / 地图 也进头行。宝箱的「已开启」是按 acct|map|cycle 归档的，
  -- 读方必须能核对这几行，否则切号或切图后会串用别的上下文。
  if acct then rows[#rows+1]='#acct='..tostring(acct) end
  if mapid then rows[#rows+1]='#map='..tostring(mapid) end
  if extra then
    for _,line in ipairs(extra) do rows[#rows+1]=line end
  end
  local oku,u=pcall(wall_now,g)
  if oku and type(u)=='number' then
    rows[#rows+1]=string.format('#updated=%.3f',u/1000)
  end
  if body and #body>0 then rows[#rows+1]=body end
  return table.concat(rows,'\n')
end

-- 心跳。消费方判活规则：now - ts < 6 秒才算在线（见设计稿 §3.2）。
local function write_heartbeat(ctx,g)
  if clock-beat_at<BEAT_INTERVAL then return end
  beat_at=clock
  local oku,u=pcall(wall_now,g)
  local ts=(oku and type(u)=='number') and string.format('%.3f',u/1000) or '?'
  local ready=false
  if ctx.world_ready then
    local okr,r=pcall(ctx.world_ready)
    ready=(okr and r) and true or false
  end
  local rows={
    '#session='..tostring(SESSION_ID or '?'),
    '#cycle='..tostring(CYCLE_ID or '?'),
    '#ts='..ts,
    '#state='..(ready and 'world' or 'loading'),
  }
  if acct then rows[#rows+1]='#acct='..tostring(acct) end
  if mapid then rows[#rows+1]='#map='..tostring(mapid) end
  ctx.write_state('heartbeat.txt',table.concat(rows,'\n')..'\n')
end

-- 玩家 id / 场景 id：trace 可能比 update_radar 先跑，这里补一次并回填
local function trace_ctx_meta(g)
  if acct==nil then
    local pm=tget(g,worldType,'<playerMgr>k__BackingField')
    local pu=pm and tget(g,pm,'<myPlayerUnit>k__BackingField')
    local pd=pu and tget(g,pu,'<playerData>k__BackingField')
    local v=pd and tget(g,pd,'<playerId>k__BackingField')
    if type(v)=='number' then acct=v end
  end
  if mapid==nil then
    local am=tget(g,worldType,'<areaManager>k__BackingField')
    local st=am and tget(g,am,'curAreaState')
    local v=st and tget(g,st,'_sceneId')
    if type(v)=='number' then mapid=v end
  end
end

local function trace_tips(ctx,g)
  local a,px,py,pz=base_frame(g,worldType)
  if not px then return end
  local ok1,sm=pcall(g.invoke,worldType,'get_SpecialMonsterHudManager',{})
  if not ok1 or not sm then return end
  local tips=g.get(sm,'m_MainScreenTipsTargets')
  if not tips then return end
  local okv,vals=pcall(g.invoke,tips,'get_Values',{})
  if not okv or not vals then return end
  local oke,en=pcall(g.invoke,vals,'GetEnumerator',{})
  if not oke or not en then return end
  -- key 枚举与 value 枚举同步推进，id 用真正的 Key（Int32）；对不上就退回 WorldMapId
  local ken=nil
  local okk,keys=pcall(g.invoke,tips,'get_Keys',{})
  if okk and keys then
    local o,e=pcall(g.invoke,keys,'GetEnumerator',{})
    if o and e then ken=e end
  end
  trace_ctx_meta(g)
  local ents={}
  local n=0
  while n<TRACE_MAX_TIPS do
    local okm,mv=pcall(g.invoke,en,'MoveNext',{})
    if not okm or not mv then break end
    local okc,v=pcall(g.invoke,en,'get_Current',{})
    if not okc or v==nil then break end
    n=n+1
    local kid
    if ken then
      local okm2,mv2=pcall(g.invoke,ken,'MoveNext',{})
      if okm2 and mv2 then
        local ok2,k=pcall(g.invoke,ken,'get_Current',{})
        if ok2 then kid=tonumber(k) end
      else
        ken=nil
      end
    end
    ents[#ents+1]=tip_entry(g,v,kid,n<=TRACE_DUMP_MAX)
  end
  local sig=table.concat(ents,';')
  -- 去重键：只认 tips 内容 + 场景 + 账号；玩家移动不算变化，否则会刷爆磁盘
  local key=tostring(mapid or '?')..'|'..tostring(acct or '?')..'|'..n..'|'..sig
  if key==trace_sig then return end
  trace_sig=key
  local unix_ms,clk=wall_now(g)
  local ts='-'
  if unix_ms then ts=string.format('%.3f',unix_ms/1000) end
  if not clk then clk='+'..string.format('%d',math.floor(clock*1000)) end
  local line=string.format('ts=%s\tclk=%s\tmap=%s\tacct=%s\tplayer=%.1f,%.1f,%.1f\tn=%d\ttips=%s',
    ts,clk,tostring(mapid or '?'),tostring(acct or '?'),px,pz,py,n,sig)
  trace[#trace+1]=line
  trace_bytes=trace_bytes+#line+1
  while trace_bytes>TRACE_MAX_BYTES and #trace>1 do
    local old=table.remove(trace,1)
    trace_bytes=trace_bytes-#old-1
  end
  ctx.write_state('tips-trace.txt',table.concat(trace,'\n'))
  ctx.write_state('tips-latest.txt',line)
end

-- 特殊奇波：m_MainScreenTipsTargets 是 Dictionary<Int32, MainScreenTipsTarget>。
-- 旧版只枚举 Keys（Int32），再去 m_AllWorldMapUnits 查 BornPos；但 AOI 表只含
-- 已加载单位，重启后远处的几只会全部变成「坐标未知」。
-- 0.5.7 直接枚举 Values：每个结构体都带 WorldMapId + RefreshPosition（世界坐标），
-- 与提示图标同源，目标在不在 AOI 都有坐标。Keys→Units 仅作为兜底。
local function scan_special(g,wt,py,px,pz,fx,fz)
  local out={}
  local ok1,sm=pcall(g.invoke,wt,'get_SpecialMonsterHudManager',{})
  if not ok1 or not sm then return out end
  local tips=g.get(sm,'m_MainScreenTipsTargets')
  if not tips then return out end

  local okv,vals=pcall(g.invoke,tips,'get_Values',{})
  if okv and vals then
    local oke,en=pcall(g.invoke,vals,'GetEnumerator',{})
    if oke and en then
      local n=0
      while n<64 do
        local okm,mv=pcall(g.invoke,en,'MoveNext',{})
        if not okm or not mv then break end
        local okc,v=pcall(g.invoke,en,'get_Current',{})
        if not okc or v==nil then break end
        n=n+1
        local id
        local okid,id0=pcall(g.get,v,'WorldMapId')
        if okid then id=tonumber(id0) end
        local okp,rp=pcall(g.get,v,'RefreshPosition')
        local x,y,z
        if okp and rp then
          local okx,x0=pcall(g.get,rp,'x')
          local oky,y0=pcall(g.get,rp,'y')
          local okz,z0=pcall(g.get,rp,'z')
          if okx then x=x0 end
          if oky then y=y0 end
          if okz then z=z0 end
        end
        -- State 只给刷新周期确认用（0=刚下发/未激活，1=已提示，2=已确认）。
        -- 不参与坐标与显示，读不到就是 nil。
        local okst,st=pcall(g.get,v,'State')
        local state=nil
        if okst then state=tonumber(st) end
        if id and x and z and not (x==0 and z==0) then
          local dh,ang=rel(px,pz,fx,fz,x,z)
          local dy=(y or py)-py
          out[#out+1]={id=id,x=x,y=y or py,z=z,dist=math.sqrt(dh*dh+dy*dy),ang=ang,dy=dy,state=state}
        elseif id then
          -- (0,0) 是 RefreshPosition 未同步时的占位值，视为坐标未知
          out[#out+1]={id=id,missing=true,state=state}
        end
      end
      if #out>0 then
        table.sort(out,function(a,b)
          if a.missing~=b.missing then return not a.missing end
          return (a.dist or 1e9)<(b.dist or 1e9)
        end)
        return out
      end
    end
  end

  -- 兜底：Keys（Int32）→ m_AllWorldMapUnits 的 BornPos
  local okk,keys=pcall(g.invoke,tips,'get_Keys',{})
  if not okk or not keys then return out end
  local oke2,en2=pcall(g.invoke,keys,'GetEnumerator',{})
  if not oke2 or not en2 then return out end
  local want,ids={},{}
  local n2=0
  while n2<64 do
    local okm2,mv2=pcall(g.invoke,en2,'MoveNext',{})
    if not okm2 or not mv2 then break end
    local okc2,k=pcall(g.invoke,en2,'get_Current',{})
    if not okc2 or k==nil then break end
    n2=n2+1
    local id=tonumber(k)
    if id then ids[#ids+1]=id; want[id]=true end
  end
  if #ids==0 then return out end
  local wm
  local okw,w1=pcall(g.get,wt,'<WorldMapMgr>k__BackingField')
  if okw then wm=w1 end
  if not wm then
    local oki,inst=pcall(g.invoke,wt,'get_Instance',{})
    if oki and inst then
      local ok3,w2=pcall(g.get,inst,'<WorldMapMgr>k__BackingField')
      if ok3 then wm=w2 end
    end
  end
  local units=wm and g.get(wm,'m_AllWorldMapUnits')
  local got={}
  if units then
    local vals2=g.invoke(units,'get_Values',{})
    local it=g.invoke(vals2,'GetEnumerator',{})
    local cnt=0
    while cnt<9000 do
      local okm3,mv3=pcall(g.invoke,it,'MoveNext',{})
      if not okm3 or not mv3 then break end
      cnt=cnt+1
      local u=g.invoke(it,'get_Current',{})
      local okid3,wid=pcall(g.get,u,'<WorldMapId>k__BackingField')
      if okid3 and wid~=nil then
        local id=tonumber(wid)
        if id and want[id] and not got[id] then
          local x,y,z=vec3(g,g.get(u,'<BornPos>k__BackingField'))
          if x then
            got[id]=true
            local dh,ang=rel(px,pz,fx,fz,x,z)
            out[#out+1]={id=id,x=x,y=y or py,z=z,dist=dh,ang=ang,dy=(y or py)-py}
          end
        end
      end
    end
  end
  for _,id in ipairs(ids) do
    if not got[id] then out[#out+1]={id=id,missing=true} end
  end
  table.sort(out,function(a,b)
    if a.missing~=b.missing then return not a.missing end
    return (a.dist or 1e9)<(b.dist or 1e9)
  end)
  return out
end

-- 0.5.23：AOI 大范围时单位数会超过旧的 3000/6000 硬上限。
-- 这里统一放到 20000，并且只有在「真的枚举到第 20001 条」时才认为被截断并告警。
local UNIT_MAX=20000        -- write_units 枚举上限（units.txt / units-full.txt）
local SCAN_UNIT_MAX=20000   -- scan_eggs 枚举上限（蛋/奇波雷达）
local unit_trunc_warned=false
local scan_unit_trunc=false
local scan_unit_trunc_warned=false

-- ===== scan_once：一键建库（，0.5.25）=====
-- 沙箱没有读文件能力，触发只能走配置项 scan_once（GUI 写 ini）：
--   1=开始，完成后由 GUI 改回 0；mod 只写 state 文件，不写配置。
-- 流程（非阻塞，全部在 on_tick 里推进）：
--   arm(临时 AOI=20.0) → scanning(2s) → settling(共 20s) → collecting → restoring → done
-- 进度每 2 秒写 scan-progress.txt；结束写 scan-done.txt。
-- 扫描期间蛋/奇波雷达的距离上限临时放大到 20000m，让 eggs.txt 里的蛋逐个出现。
-- 注意：Lua 侧无法读写 eggs.json（它是 PS 历史库，见 CONTRACT.md §10），
-- 因此这里输出 scan-eggs.txt 作为「本次新建的蛋」增量清单，供 PS/GUI 合并。
local SCAN_ONCE_SCALE=20.0
local SCAN_ONCE_SCANNING=2
local SCAN_ONCE_SETTLE=20
-- 周期一致性（复审 P2-2）。ok=false 表示扫描开始或期间无法证明数据属于单一周期，
-- 此时结果照样写文件（可用来诊断），但 scan-done 写 cycle_ok=0，GUI 一律不提交。
-- 一个表装三样东西（主 chunk 的 local 有 200 硬上限，202 时游戏直接加载失败）：
--   valid/reason/told  单位表快照有效性（复审第 3 轮 P1）
--   wr_*               snapshot.txt 的写盘去重
--   cyc_ok/cyc_changed 扫描周期一致性（复审 P2-2）
local snap={valid=true,partial=false,reason=nil,told=nil,wr_body='',wr_meta='',wr_at=0,
            cyc_ok=true,cyc_changed=false}
local SCAN_ONCE_EGG_MAXM=20000
local scan_once_phase='idle'
local scan_once_start=0
-- 本次扫描的唯一 id；GUI 用 scan-progress 记住它，再和 scan-done 严格比对
local scan_once_id=nil
-- 开始扫描那一刻的世界周期。跨 04:00 的扫描必须拿它和提交时的权威周期比对，
-- 否则「刷新前采样 + 刷新后完成」会被整表写进新周期（第三方评估 P2-1）。
local scan_once_cycle=nil
local scan_once_aoi_orig=nil
local scan_once_aoi_touched=false
local scan_once_restore_retry_at=-1
local scan_once_progress_at=-1
local scan_once_eggs={}
-- 最近一次采样「当帧」看到的 id -> true。写 scan-eggs 前用它做终帧复核：
-- 扫描期间出现过、但最后一帧已经不在了的实体（已拾取残留、加载占位、AOI 抖动）
-- 不能进结果，否则用户按坐标跑过去只能看到空气（幽灵蛋）。
local scan_last_frame=nil
-- 已经进过结果的 id 连续缺席次数；够阈值就从结果里撤掉
local scan_miss={}
-- 最近一次采样看到的 obj31 / obj3 数量，collecting 阶段用它做严格判定
local scan_last_cands=0
local scan_last_shells=0
local scan_once_egg_total=0
-- 宝箱（ObjectType==33）：与蛋共用同一套扫描流程，单独落 scan-chests.txt。
-- 只记录「此刻存在哪些、在哪」，不记录刷新时间——刷新由服务端驱动，
-- 本地存下来的时间戳没有参考价值。用途是让用户拿着坐标直接跑过去确认。
-- 宝箱扫描状态：合并成一个 table，主 chunk 的 local 有 200 个硬上限。
-- mem 是「按 acct|map 累积的点位并集」：AOI 20 倍的实际覆盖半径随玩家位置浮动，
-- 单次扫描可能漏掉最远的那几个（实测同一张图两次扫描 17 / 15 个），
-- 而宝箱点位是固定的、只刷新不搬家，所以多次扫描取并集才是真正的「全图」。
local chestScan={list={},hits={},miss={},frame=nil,text='',mem={}}
-- 宝箱判据（契约 §7.1）。实测证据（2026-12-08 probe172，全表 4915 单位）：
--   ObjectType==33 共 15 个，blueprintId 全部 300205，SpawnerId 是 14 个 50062 + 1 个 50060。
-- 结论：blueprintId 才是「同一类紫色宝箱」的稳定判据；SpawnerId 只是刷新点分组，
-- 出现两种取值天然可能，不能拿来排除（旧契约写死 50062，那个 50060 的点会被误排除）。
-- 配套 range=3 交互点只在近距离 AOI 才加载，全图扫描时读不到，所以只作观测、不作排除。
-- 判据常量直接内联：主 chunk 的 local 不够用了（见文件里关于 200 上限的说明）。
-- CHEST_OBJ = 33，CHEST_BLUEPRINT = 300205
-- 本次扫描的判据诊断计数（scan_once_arm 重置）
local chest_diag={bp_ok=0,bp_skip=0,bp_unknown=0,skip={}}

-- 读 m_CreateDataCache.blueprintId；读不到返回 nil（字段缺失/反射失败/被裁剪）。
local function chest_blueprint(g,u)
  local okc,cdc=pcall(g.get,u,'m_CreateDataCache')
  if not okc or cdc==nil then return nil end
  local okb,bp=pcall(g.get,cdc,'blueprintId')
  if not okb then return nil end
  return tonumber(bp)
end

-- 紫色宝箱的唯一判定入口：扫描建库与实时雷达都走这里，避免两条路径判据不一致。
-- diag=true 时累计诊断计数（建库用；雷达 0.25s 一轮不记，省开销）。
local function chest_match(g,u,obj,diag)
  if obj~=33 then return false end
  local bp=chest_blueprint(g,u)
  if bp==nil then
    -- 字段读不到时降级放行：宁可多收一个点位，也不能把真箱子漏出全图清单。
    if diag then chest_diag.bp_unknown=chest_diag.bp_unknown+1 end
    return true
  end
  if bp~=300205 then
    if diag then
      chest_diag.bp_skip=chest_diag.bp_skip+1
      if #chest_diag.skip<10 then
        local x,_,z=vec3(g,g.get(u,'<BornPos>k__BackingField'))
        chest_diag.skip[#chest_diag.skip+1]=string.format('%.1f,%.1f(bp=%d)',x or 0,z or 0,bp)
      end
    end
    return false
  end
  if diag then chest_diag.bp_ok=chest_diag.bp_ok+1 end
  return true
end
local scan_once_units=0
local scan_once_ok=true
local scan_once_mem_cleared=false
-- 扫描完整性状态。ok 只表示「流程跑完」，能不能用要看 complete。
local scan_once_complete=true     -- 枚举正常结束、没有异常分支
local scan_once_truncated=false   -- 撞到 UNIT_MAX 被截断
local scan_once_aoi_applied=true  -- AOI 写入并通过读回验证
local scan_once_restore_ok=true   -- AOI 已还原
local scan_once_error=nil         -- 失败原因（写进 scan-done 的 error 字段）
-- 最近一次 scan_collect 的结构化结果，由调用方同步到上面的 scan_once_*
local scan_collect_status={ok=true,complete=true,truncated=false,error=nil}
local scan_key_prev=false
local last_scan_eggs=''

local function scan_once_active()
  return scan_once_phase=='scanning' or scan_once_phase=='settling'
    or scan_once_phase=='collecting' or scan_once_phase=='restoring'
end

local function scan_world_units(g)
  local okw,wm=pcall(g.get,worldType,'<WorldMapMgr>k__BackingField')
  if not okw or not wm then return nil end
  return select(2,pcall(g.get,wm,'m_AllWorldMapUnits'))
end

local function scan_units_count(g)
  local units=scan_world_units(g)
  if not units then return 0 end
  local ok,c=pcall(g.invoke,units,'get_Count',{})
  if ok and type(c)=='number' then return c end
  local ok2,c2=pcall(g.get,units,'Count')
  if ok2 and type(c2)=='number' then return c2 end
  return scan_once_units
end

-- 蛋的稳定性阈值。扫描期间每 2 秒采一次，只有连续 N 次都出现在
-- m_AllWorldMapUnits 里的 id 才写进结果。这和 tips 的幽灵过滤是同一个道理：
-- 这张全量单位表会短暂包含"坐标有但现场没东西"的条目（已拾取残留、别的图、
-- 加载占位），单次采样撞上就会变成幽灵蛋。
local SCAN_STABLE_HITS=3
-- 已经进过结果的实体，连续缺席这么多次采样就从结果里撤掉（含"扫描中被拾取"）
local SCAN_MISS_HITS=2
-- 蛋与「可交互外壳」(obj3) 的配对半径。实测真蛋 0~0.7m 内必有外壳（KB 05 §3.1），
-- 这里放宽到 1.5m 吸收浮点误差；超过它就当空刷新点，不算可拾取的蛋。
local EGG_SHELL_RADIUS=1.5
-- 空鸟窝的实体特征（2026-12-07 实测样本，具体 id 不入库）：
--   1) m_DestroyCD 为负（生命周期已结束、正在销毁倒计时）
--   2) SpawnerId 是 550001 / 552013，而正常蛋是 550018~550028
-- 两条都命中就当空窝排除。注意：一窝两蛋是合法现象，这里不按坐标去重。
local EGG_SPAWNER_DENY={[550001]=true,[552013]=true}
local scan_hits={}      -- id -> 连续出现次数

-- 枚举全部 unit，把 ObjectType==31（蛋）的 id+BornPos 并入 scan_once_eggs。
-- 不再用 return 0,0 表示失败（那是普通返回值，外层 pcall 抓不到）。
-- 取不到集合 / Values / Enumerator、MoveNext 抛异常、撞到 UNIT_MAX 全部通过
-- scan_collect_status 报给调用方，由 scan-done 的 complete/truncated 字段落地。
local function scan_collect(g,ctx)
  local units=scan_world_units(g)
  if not units then
    scan_collect_status={ok=false,complete=false,truncated=false,error='取不到 m_AllWorldMapUnits'}
    return 0,0
  end
  local okv,vals=pcall(g.invoke,units,'get_Values',{})
  if not okv or not vals then
    scan_collect_status={ok=false,complete=false,truncated=false,error='取不到 Values'}
    return 0,0
  end
  local oke,it=pcall(g.invoke,vals,'GetEnumerator',{})
  if not oke or not it then
    scan_collect_status={ok=false,complete=false,truncated=false,error='取不到 Enumerator'}
    return 0,0
  end
  local n,added=0,0
  local cands={}      -- 本次采样看到的 obj31（含存活判定与诊断字段）
  local shells={}     -- 本次采样看到的 obj3（蛋的可交互外壳）
  local chests={}     -- 本次采样看到的 obj33（宝箱）
  local diag={}
  local truncated=false
  while n<UNIT_MAX do
    local okm,mv=pcall(g.invoke,it,'MoveNext',{})
    if not okm then
      scan_collect_status={ok=false,complete=false,truncated=truncated,
        error='MoveNext 抛异常，枚举中途断掉'}
      return n,added
    end
    if not mv then break end
    n=n+1
    local okc,u=pcall(g.invoke,it,'get_Current',{})
    if not okc then
      -- 反射失败时错误对象会被当成单位对象传下去，该单位被静默跳过，
      -- 循环结束仍写 complete=1 —— 就是"少采集了却报完整"。
      scan_collect_status={ok=false,complete=false,truncated=truncated,
        error='get_Current 抛异常，枚举在当前项中断'}
      return n,added
    end
    local okt,obj=pcall(g.get,u,'ObjectType')
    if okt and obj==3 then
      -- 蛋的「可交互外壳」（WorldItem）。真蛋 0~0.7m 内必定有一个（KB 05 §3.1），
      -- 大型鸟窝在没刷出可拾取物时不带外壳。用这条配对关系区分"能捡"和"只是刷在表里"。
      local sx,_,sz=vec3(g,g.get(u,'<BornPos>k__BackingField'))
      if sx and sz then
        shells[#shells+1]={x=sx,z=sz,
          spawner=tonumber(select(2,pcall(g.get,u,'<SpawnerId>k__BackingField')))}
      end
    elseif okt and obj==33 then
      -- 宝箱：和蛋同一张全量单位表，只是 ObjectType 不同。
      -- 判据统一走 chest_match（obj33 + blueprintId 300205），见文件上部说明。
      -- 每个宝箱实测都配一个 range=3 的 DefaultWorldInteractAction，交互点与实体坐标重合，
      -- 但交互点是近距离 AOI 才加载的，全图扫描时读不到，所以不作排除依据。
      if chest_match(g,u,obj,true) then
        local cid=tonumber(select(2,pcall(g.get,u,'<WorldMapId>k__BackingField')))
        local cx,cy,cz=vec3(g,g.get(u,'<BornPos>k__BackingField'))
        if cid and cx and cz then
          chests[#chests+1]={id=cid,x=cx,y=cy or 0,z=cz,
            spawner=tonumber(select(2,pcall(g.get,u,'<SpawnerId>k__BackingField')))}
        end
      end
    elseif okt and obj==31 then
      local id=tonumber(select(2,pcall(g.get,u,'<WorldMapId>k__BackingField')))
      local x,y,z=vec3(g,g.get(u,'<BornPos>k__BackingField'))
      if id and x and z then
        -- 用真实字段判活。g.fields dump 出来的是这组名字：
        --   m_Disposed / m_LogicActive / m_ViewActive / m_DestroyCD / m_DelayDestroyType
        -- 已拾取的蛋会先置 Disposed 或把 DestroyCD 打成负数，之后才从表里消失。
        local alive=true
        local okd,disposed=pcall(g.get,u,'m_Disposed')
        if okd and disposed==true then alive=false end
        local okl,logic=pcall(g.get,u,'m_LogicActive')
        if okl and logic==false then alive=false end
        local okv,view=pcall(g.get,u,'m_ViewActive')
        if okv and view==false then alive=false end
        local function fv(name)
          local ok,val=pcall(g.get,u,name)
          if not ok then return 'ERR' end
          if val==nil then return 'nil' end
          if type(val)=='number' or type(val)=='string' or type(val)=='boolean' then
            return tostring(val)
          end
          return '<'..type(val)..'>'
        end
        cands[#cands+1]={id=id,x=x,y=y or 0,z=z,alive=alive,
          disposed=fv('m_Disposed'),logic=fv('m_LogicActive'),view=fv('m_ViewActive'),
          cd=fv('m_DestroyCD'),dtype=fv('m_DelayDestroyType'),
          spawner=fv('<SpawnerId>k__BackingField'),aoid=fv('m_DefaultAOIContainerId'),
          spawner_num=tonumber(select(2,pcall(g.get,u,'<SpawnerId>k__BackingField'))),
          cd_num=tonumber(select(2,pcall(g.get,u,'m_DestroyCD')))}
      end
    end
  end
  -- 撞到 UNIT_MAX 后再探一条，确认是不是真被截断（旧版直接停，不报）
  if n>=UNIT_MAX then
    local okm,mv=pcall(g.invoke,it,'MoveNext',{})
    if okm and mv then
      truncated=true
    elseif not okm then
      -- 探测本身抛异常 → 既不能证明「刚好 20000 条」，也不能证明「还有第 20001 条」。
      -- 复审 P2-1：旧实现让这种未知继续以 ok=1, complete=1 上报，等于把未知当完整。
      scan_collect_status={ok=false,complete=false,truncated=true,
        error=string.format('枚举到 %d 条上限后探测下一条抛异常，无法确认是否还有单位',UNIT_MAX)}
      return n,added
    end
  end
  -- 配对：每个 obj31 找最近的 obj3 外壳。没有外壳 = 空刷新点（鸟窝没刷出蛋），
  -- 光凭它写进结果就会变成"走过去什么都没有"的幽灵蛋。
  local function nearest_shell(x,z)
    local best,bsp=nil,nil
    for _,s in ipairs(shells) do
      local dx,dz=s.x-x,s.z-z
      local d=math.sqrt(dx*dx+dz*dz)
      if not best or d<best then best=d; bsp=s.spawner end
    end
    return best,bsp
  end
  local frame={}      -- 本次采样最终认可的蛋
  local no_shell=0
  local cd_skip=0
  local sp_skip=0
  -- 自保护：本次一个 obj3 都没看到时，很可能是外壳没加载（而不是所有蛋都是空巢）。
  -- 这种情况下退回旧行为（不过滤），避免把整张图的蛋判成空巢。
  local shell_filter=#shells>0
  for _,c in ipairs(cands) do
    local pair,pair_sp=nearest_shell(c.x,c.z)
    local keep=c.alive
    -- 空鸟窝判据 1：销毁倒计时为负（生命周期已结束）
    if keep and c.cd_num and c.cd_num<0 then
      keep=false
      cd_skip=cd_skip+1
    end
    -- 空鸟窝判据 2：生成器是「巢」（550001/552013）→ **扫描建库**一律排除。
    -- 这里刻意用单条件（实时雷达那边是「巢 spawner + 无外壳」双条件），因为：
    --   · 2026-12-09 实测：一次扫描给出 4 个蛋，其中 spawner=550001 的两个
    --     （2100014 / 2100030，788m / 908m）走过去什么都没有，是空窝；
    --   · 但真蛋也可能用它（300031，曾经被这条规则误杀）——那种蛋玩家走近时
    --     实时雷达会自己看到，不依赖扫描收录。
    -- 于是两条路径分工：扫描宁可漏（不收录巢 spawner 的蛋），实时宁可多（有外壳就显示）。
    if keep and c.spawner_num and EGG_SPAWNER_DENY[c.spawner_num] then
      keep=false
      sp_skip=sp_skip+1
    end
    -- 空鸟窝判据 3：连可交互外壳都没有
    if keep and shell_filter and (pair==nil or pair>EGG_SHELL_RADIUS) then
      keep=false
      no_shell=no_shell+1
    end
    if keep then frame[c.id]={id=c.id,x=c.x,y=c.y,z=c.z} end
    -- 诊断：记录每个 obj31 的关键字段 + 最近 obj3 距离/生成器，用来复盘幽灵蛋。
    if #diag<200 then
      diag[#diag+1]=string.format(
        '%d,%.1f,%.1f,hit=%d,pair=%s,pairsp=%s,alive=%s,disposed=%s,logic=%s,view=%s,cd=%s,dtype=%s,spawner=%s,aoid=%s',
        c.id,c.x,c.z,scan_hits[c.id] or 0,
        pair and string.format('%.2f',pair) or 'none',
        pair_sp and tostring(pair_sp) or 'none',
        tostring(c.alive),c.disposed,c.logic,c.view,c.cd,c.dtype,c.spawner,c.aoid)
    end
  end
  if #cands>0 or #shells>0 then
    ctx.log(string.format('scan_once: obj31=%d obj3=%d cd排除=%d spawner排除=%d 无外壳=%d',
      #cands,#shells,cd_skip,sp_skip,no_shell))
  end
  -- 连续命中计数：本次没出现的直接清零，够阈值才进最终结果
  for id in pairs(scan_hits) do
    if not frame[id] then scan_hits[id]=nil end
  end
  -- 消失计数：进过结果的实体如果连续 SCAN_MISS_HITS 次采样都不在 frame 里，
  -- 说明它在扫描窗口内被拾取/被回收了，必须从结果里撤掉，否则就是幽灵蛋。
  local removed=0
  for id in pairs(scan_once_eggs) do
    if frame[id] then
      scan_miss[id]=nil
    else
      scan_miss[id]=(scan_miss[id] or 0)+1
      if scan_miss[id]>=SCAN_MISS_HITS then
        scan_once_eggs[id]=nil
        scan_miss[id]=nil
        removed=removed+1
      end
    end
  end
  for id,e in pairs(frame) do
    scan_hits[id]=(scan_hits[id] or 0)+1
    if scan_hits[id]>=SCAN_STABLE_HITS then
      if not scan_once_eggs[id] then added=added+1 end
      scan_once_eggs[id]=e
    end
  end
  scan_once_units=n
  if added>0 then scan_once_egg_total=scan_once_egg_total+added end
  if removed>0 then
    scan_once_egg_total=scan_once_egg_total-removed
    if scan_once_egg_total<0 then scan_once_egg_total=0 end
    ctx.log('scan_once: 撤掉 '..removed..' 个扫描期间消失的实体')
  end
  -- 记下当帧 id 集合，供写结果前做终帧复核
  local lastf={}
  for id in pairs(frame) do lastf[id]=true end
  scan_last_frame=lastf
  local paired=0
  for _ in pairs(frame) do paired=paired+1 end
  if #diag>0 then
    pcall(ctx.write_state,'scan-diag.txt',
      string.format('#cur_map=%s\n#obj31=%d obj3=%d paired=%d no_shell=%d\n',
        tostring(mapid),#cands,#shells,paired,no_shell)..table.concat(diag,'\n')..'\n')
  end
  -- 记录本次采样的数量，留到 collecting 阶段做严格判定：
  -- 中途某一帧 obj3 暂时没加载不应该把整轮侦察判死。
  scan_last_cands=#cands
  scan_last_shells=#shells
  -- 宝箱：第一帧看到就算（它是常驻实体，不像蛋有外壳/空巢问题）；
  -- 连续 SCAN_MISS_HITS 次采样都不在 → 说明扫描期间被开启/被回收，撤掉。
  local cframe={}
  -- 同坐标覆盖成「最新一次扫到的 id」：重登后 id 会变，但点位不变
  for _,c in ipairs(chests) do
    cframe[string.format('%.1f,%.1f',c.x,c.z)]=c
  end
  for id in pairs(chestScan.hits) do
    if not cframe[id] then chestScan.hits[id]=nil end
  end
  for id in pairs(chestScan.list) do
    if cframe[id] then
      chestScan.miss[id]=nil
    else
      chestScan.miss[id]=(chestScan.miss[id] or 0)+1
      if chestScan.miss[id]>=SCAN_MISS_HITS then
        chestScan.list[id]=nil
        chestScan.miss[id]=nil
      end
    end
  end
  for id,c in pairs(cframe) do
    chestScan.hits[id]=(chestScan.hits[id] or 0)+1
    chestScan.list[id]=c
  end
  chestScan.frame=cframe
  scan_collect_status={ok=true,complete=not truncated,truncated=truncated,error=nil}
  return n,added
end

local function scan_eggs_text()
  local list={}
  for _,e in pairs(scan_once_eggs) do list[#list+1]=e end
  table.sort(list,function(a,b) return a.id<b.id end)
  local rows={}
  -- 首行写 #scan_id=<id> 注释，GUI 读时跳过 # 开头的行；
  -- 旧版文件没有这一行，解析器照常工作（向后兼容）。
  if scan_once_id then rows[#rows+1]='#scan_id='..scan_once_id end
  for _,e in ipairs(list) do
    rows[#rows+1]=string.format('%d,%.1f,%.1f,%.1f',e.id,e.x,e.y or 0,e.z)
  end
  return table.concat(rows,'\n'),#list
end

-- 宝箱清单：id,x,z,spawner。故意不含刷新时间——刷新由服务端驱动，
-- 本地存下来的时间戳没有参考价值，只需要知道「它会刷新」这个事实。
local function scan_chests_text()
  -- 优先用「本次扫描已并入累积表」的并集；进度阶段还没并表时退回当次结果。
  local k=tostring(acct or '?')..'|'..tostring(mapid or '?')
  local src=chestScan.mem[k] or chestScan.list
  local list={}
  for _,c in pairs(src) do list[#list+1]=c end
  table.sort(list,function(a,b) return a.id<b.id end)
  local rows={}
  -- 2.0：扫描清单必须带周期身份。GUI 只接受「本周期」的清单，
  -- 上一周期的结果留着做诊断，但不作为本周期点位来源。
  if SESSION_ID then rows[#rows+1]='#session='..SESSION_ID end
  if scan_once_cycle then rows[#rows+1]='#cycle='..tostring(scan_once_cycle) end
  if acct then rows[#rows+1]='#acct='..tostring(acct) end
  if mapid then rows[#rows+1]='#map='..tostring(mapid) end
  if scan_once_id then rows[#rows+1]='#scan_id='..scan_once_id end
  for _,c in ipairs(list) do
    rows[#rows+1]=string.format('%d,%.1f,%.1f,%s',c.id,c.x,c.z,tostring(c.spawner or 0))
  end
  return table.concat(rows,'\n'),#list
end

local function scan_progress(ctx,g,phase)
  local el=clock-scan_once_start
  if el<0 then el=0 end
  local unix=nil
  local oku,u=pcall(wall_now,g)
  if oku and type(u)=='number' then unix=math.floor(u/1000) end
  local aoi=nil
  if aoi_type then
    local okc,c=pcall(g.get,aoi_type,'s_AOIRangeScale')
    if okc and type(c)=='number' then aoi=c end
  end
  local txt=string.format(
    'phase=%s\nelapsed=%.1f\neggs=%d\nunits=%d\nscan_id=%s\ncycle=%s\naoi=%s\naoi_orig=%s\nacct=%s\nmap=%s\nscan_once=1\nupdated_at=%s\n',
    phase,el,scan_once_egg_total,scan_once_units,scan_once_id or '?',
    scan_once_cycle and tostring(scan_once_cycle) or '?',
    aoi and string.format('%.2f',aoi) or '?',
    scan_once_aoi_orig and string.format('%.2f',scan_once_aoi_orig) or '?',
    acct and tostring(acct) or '?',mapid and tostring(mapid) or '?',
    unix and tostring(unix) or '?')
  ctx.write_state('scan-progress.txt',txt)
  local etxt,n=scan_eggs_text()
  if etxt~=last_scan_eggs then
    last_scan_eggs=etxt
    ctx.write_state('scan-eggs.txt',etxt)
  end
  local ctxt=scan_chests_text()
  if ctxt~=chestScan.text then
    chestScan.text=ctxt
    ctx.write_state('scan-chests.txt',ctxt)
  end
  return n
end

-- 内部：清空「当前账号+当前地图」的蛋记忆（一键建库重新建档时调用，不对外暴露）
local function clear_egg_mem_scope()
  local pre=tostring(acct or '?')..'|'..tostring(mapid or '?')..'|'
  local n=0
  for k in pairs(egg_mem) do
    if k:sub(1,#pre)==pre then egg_mem[k]=nil; n=n+1 end
  end
  return n
end

-- scan_id 只需单次会话内唯一；优先用墙钟秒，读不到用会话时钟。
-- os.time / math.random 在沙箱里可能被裁掉，所以全部 pcall 保护。
local function new_scan_id(g)
  local sec=nil
  local oku,u=pcall(wall_now,g)
  if oku and type(u)=='number' then sec=math.floor(u/1000) end
  if not sec then
    local oko,v=pcall(function() return os.time() end)
    if oko and type(v)=='number' then sec=v end
  end
  if not sec then sec=math.floor(clock) end
  local r=nil
  local okr,rv=pcall(math.random,1000,9999)
  if okr and type(rv)=='number' then r=rv end
  if not r then r=1000+(math.floor(clock*1000)%9000) end
  return tostring(sec)..'-'..tostring(r)
end

-- 建库失败统一出口：契约 §12.5 的失败分支（ok=0），同样带 scan_id
local function scan_done_fail(ctx,g,reason)
  scan_once_ok=false
  scan_once_complete=false
  scan_once_error=reason or 'unknown'
  scan_once_phase='done'
  local unix=nil
  local oku,u=pcall(wall_now,g)
  if oku and type(u)=='number' then unix=math.floor(u/1000) end
  local function b(v) return v and '1' or '0' end
  ctx.write_state('scan-done.txt',string.format(
    'finished_at=%s\neggs=0\nelapsed=0.0\nok=0\nscan_id=%s\ncycle=%s\ncomplete=0\ntruncated=%s\naoi_applied=%s\nrestore_ok=%s\nerror=%s\n',
    unix and tostring(unix) or '?',scan_once_id or '?',
    scan_once_cycle and tostring(scan_once_cycle) or '?',
    b(scan_once_truncated),b(scan_once_aoi_applied),b(scan_once_restore_ok),
    tostring(reason or 'unknown'):gsub('[\r\n]',' ')))
  if reason then ctx.log('scan_once: '..reason) end
end

local function scan_once_arm(g,ctx)
  scan_once_start=clock
  scan_once_id=new_scan_id(g)
  scan_once_cycle=CYCLE_ID
  -- 开始时周期未知 → 这批数据无法归属到某一天，直接标记不可提交（复审 P2-2）。
  snap.cyc_ok=(CYCLE_ID~=nil)
  snap.cyc_changed=false
  if not snap.cyc_ok then
    ctx.log('scan_once: 开始时世界周期未知，本次结果将标记为不可提交（cycle_ok=0）')
  end
  scan_once_eggs={}
  scan_hits={}
  scan_miss={}
  chestScan.list={}
  chestScan.hits={}
  chestScan.miss={}
  chestScan.frame=nil
  chest_diag={bp_ok=0,bp_skip=0,bp_unknown=0,skip={}}
  scan_last_frame=nil
  scan_once_egg_total=0
  scan_once_units=scan_units_count(g)
  scan_once_ok=true
  scan_once_mem_cleared=false
  scan_once_progress_at=-1
  -- 每次开扫都重置完整性状态
  scan_once_complete=true
  scan_once_truncated=false
  scan_once_aoi_applied=true
  scan_once_restore_ok=true
  scan_once_error=nil
  scan_collect_status={ok=true,complete=true,truncated=false,error=nil}
  scan_once_phase='scanning'
  if not aoi_type then
    aoi_type=g.find('Lens.Gameplay.Modules.Azur','WorldAOIMgr')
  end
  if not aoi_type then
    scan_done_fail(ctx,g,'找不到 WorldAOIMgr，无法临时放大 AOI')
    return
  end
  -- 先保存原值再改；读不到原值就放弃本次建库（绝不写猜测值）
  local read=function() return g.get(aoi_type,'s_AOIRangeScale') end
  local write=function(v) return g.set(aoi_type,'s_AOIRangeScale',v) end
  local orig,okw,back=param_apply(ctx,'AOI缩放(建库)',read,write,SCAN_ONCE_SCALE,nil)
  if orig==nil then
    scan_done_fail(ctx,g,'AOI 原值读取失败，放弃本次建库（不写猜测值）')
    return
  end
  scan_once_aoi_orig=orig
  scan_once_aoi_touched=true   -- 原值已保存；即使写入失败也要走还原/验证
  -- 写入没通过读回验证时，本次数据可能不完整 → 记下来，不当作完整成功
  scan_once_aoi_applied=(okw==true)
  if not okw then
    ctx.log('scan_once: AOI 写入未通过读回验证，本次结果将标记为不完整（aoi_applied=0）')
  end
  ctx.log(string.format('scan_once: 开始建库 AOI %.2f -> %s（临时 %.0f%%，等待 %d 秒，写入%s）',
    orig, back and string.format('%.2f',back) or '?', SCAN_ONCE_SCALE*100, SCAN_ONCE_SETTLE,
    okw and '已验证' or '未验证'))
  scan_progress(ctx,g,'scanning')
end

local function scan_once_restore(g,ctx)
  scan_once_phase='restoring'
  scan_progress(ctx,g,'restoring')
  local okr=false
  if aoi_type and scan_once_aoi_orig~=nil then
    local read=function() return g.get(aoi_type,'s_AOIRangeScale') end
    local write=function(v) return g.set(aoi_type,'s_AOIRangeScale',v) end
    local before=param_read(read)
    local res=param_restore(ctx,'AOI缩放(建库)',read,write,scan_once_aoi_orig)
    okr=(res==true)
    if res=='conflict' then
      -- 终态：保留对方的值，绝不重试；restore_ok=0 让 GUI 如实告警
      ctx.log(string.format('scan_once: AOI 已被其他 mod 改为 %s，放弃还原（保留对方值）',
        before and string.format('%.2f',before) or '?'))
    elseif okr then
      ctx.log(string.format('scan_once: AOI 还原 %s -> %.2f（读回验证通过）',
        before and string.format('%.2f',before) or '?',scan_once_aoi_orig))
    elseif res=='unknown' then
      ctx.log(string.format('scan_once: AOI 当前值读不到，无法确认是否被其他 mod 改动，本轮不写回（on_tick 每秒重试，目标 %.2f）',
        scan_once_aoi_orig))
    else
      ctx.log(string.format('scan_once: AOI 还原到 %.2f 未通过读回验证，on_tick 将每秒重试',
        scan_once_aoi_orig))
    end
  else
    ctx.log('scan_once: 没有 AOI 原值快照，跳过还原（不写猜测值）')
  end
  -- conflict 不进入重试；只有可重试失败才保留 touched
  scan_once_aoi_touched=(not okr) and scan_once_aoi_orig~=nil
    and not param_conflict['AOI缩放(建库)']
  scan_once_restore_ok=okr
end

-- 还原失败后的限频重试（每秒最多一次）
local function scan_once_retry_restore(ctx,g)
  if not scan_once_aoi_touched then return end
  if scan_once_active() then return end
  if param_conflict['AOI缩放(建库)'] then
    -- 终态冲突：停止重试，保留其他 mod 的值
    scan_once_aoi_touched=false
    scan_once_restore_ok=false
    ctx.log('scan_once: AOI 冲突已记终态，停止重试（保留对方值）')
    return
  end
  if scan_once_restore_retry_at>=0 and clock-scan_once_restore_retry_at<1 then return end
  scan_once_restore_retry_at=clock
  if not aoi_type or scan_once_aoi_orig==nil then return end
  local read=function() return g.get(aoi_type,'s_AOIRangeScale') end
  local write=function(v) return g.set(aoi_type,'s_AOIRangeScale',v) end
  if param_restore(ctx,'AOI缩放(建库)',read,write,scan_once_aoi_orig)==true then
    scan_once_aoi_touched=false
    param_warn_last['scan_once_begin']=nil
    ctx.log(string.format('scan_once: AOI 延迟还原成功（%.2f）',scan_once_aoi_orig))
  end
end

local function scan_once_finish(g,ctx)
  local el=clock-scan_once_start
  local unix=nil
  local oku,u=pcall(wall_now,g)
  if oku and type(u)=='number' then unix=math.floor(u/1000) end
  -- ok/complete/truncated/aoi_applied/restore_ok/cycle_ok 分别写，
  -- GUI 只有 ok=1 且 complete=1 且 truncated=0 且 aoi_applied=1 且 cycle_ok=1 才允许整表替换。
  local function b(v) return v and '1' or '0' end
  local tail=string.format('complete=%s\ntruncated=%s\naoi_applied=%s\nrestore_ok=%s\ncycle_ok=%s\n',
    b(scan_once_complete),b(scan_once_truncated),b(scan_once_aoi_applied),b(scan_once_restore_ok),
    b(snap.cyc_ok))
  if scan_once_ok then
    ctx.write_state('scan-done.txt',string.format(
      'finished_at=%s\neggs=%d\nelapsed=%.1f\nok=1\nunits=%d\nacct=%s\nmap=%s\nscan_id=%s\ncycle=%s\n%s',
      unix and tostring(unix) or '?',scan_once_egg_total,el,scan_once_units,
      acct and tostring(acct) or '?',mapid and tostring(mapid) or '?',scan_once_id or '?',
      scan_once_cycle and tostring(scan_once_cycle) or '?',tail))
  else
    -- 收集异常等失败：保留诊断字段但 ok=0（GUI 只认 ok=1），scan_id 与本次一致
    ctx.write_state('scan-done.txt',string.format(
      'finished_at=%s\neggs=0\nelapsed=%.1f\nok=0\nunits=%d\nacct=%s\nmap=%s\nscan_id=%s\ncycle=%s\n%serror=%s\n',
      unix and tostring(unix) or '?',el,scan_once_units,
      acct and tostring(acct) or '?',mapid and tostring(mapid) or '?',scan_once_id or '?',
      scan_once_cycle and tostring(scan_once_cycle) or '?',tail,
      (scan_once_error or 'unknown'):gsub('[\r\n]',' ')))
  end
  scan_once_phase='done'
  scan_progress(ctx,g,'done')
  ctx.log(string.format('scan_once: 完成 eggs=%d elapsed=%.1fs ok=%s complete=%s truncated=%s aoi_applied=%s restore_ok=%s cycle_ok=%s scan_id=%s',
    scan_once_egg_total,el,tostring(scan_once_ok),tostring(scan_once_complete),
    tostring(scan_once_truncated),tostring(scan_once_aoi_applied),tostring(scan_once_restore_ok),
    tostring(snap.cyc_ok),scan_once_id or '?'))
  -- 宝箱判据诊断：只在一份扫描结束时报一次，避免每 2 秒采样刷屏。
  -- 计数是**累计采样次数**（每次采样都会把当时表里的 obj33 过一遍判据），
  -- 不是「本次发现多少个宝箱」——点位数看 scan-chests.txt 的行数。
  if chest_diag.bp_ok+chest_diag.bp_skip+chest_diag.bp_unknown>0 then
    ctx.log(string.format('scan_once: 宝箱判据 采样命中 %d 次 / 蓝图不符排除 %d / 字段读不到降级 %d%s',
      chest_diag.bp_ok,chest_diag.bp_skip,chest_diag.bp_unknown,
      #chest_diag.skip>0 and ('（排除点位 '..table.concat(chest_diag.skip,'、')..'）') or ''))
  end
end

-- 两个入口（配置 scan_once / 热键 scan_key）共用的启动函数：
-- 扫描进行中不重入；已 done/aborted 时允许再次启动（热键重复扫描）
local function scan_once_begin(ctx,g)
  if scan_once_active() then return false end
  -- 上次 AOI 还原还没成功时先补一次；仍失败就不开新扫描，
  -- 避免把「已经放大过的值」当成新一次的原值快照。
  scan_once_retry_restore(ctx,g)
  if scan_once_aoi_touched then
    -- 去重：配置入口每帧都会重试开始，别把这条警告刷满日志
    param_warn(ctx,'scan_once_begin','scan_once: 上次 AOI 尚未还原，暂不开始新扫描')
    return false
  end
  scan_once_phase='idle'
  scan_once_arm(g,ctx)
  return true
end

-- 把最近一次 scan_collect 的结构化结果合并进扫描状态。
-- 失败或截断一旦出现就保留（后面某次正常的采样不能把它洗白）。
local function scan_once_absorb_status()
  local st=scan_collect_status
  if not st.ok then
    scan_once_ok=false
    scan_once_error=st.error or 'collect failed'
    scan_once_complete=false
  end
  if not st.complete then scan_once_complete=false end
  if st.truncated then scan_once_truncated=true end
end

local function scan_once_tick(ctx,g)
  local v=ctx.setting('scan_once',0)
  local want=0
  if type(v)=='number' then want=math.floor(v) end
  if want==1 and scan_once_phase=='idle' then
    scan_once_begin(ctx,g)
    return
  end
  -- 配置入口没开时，done/aborted 回到 idle；但正在进行的扫描（可能由热键启动）要继续推进
  if want~=1 and (scan_once_phase=='done' or scan_once_phase=='aborted') then
    scan_once_phase='idle'
  end
  if scan_once_phase~='scanning' and scan_once_phase~='settling' then return end
  -- 扫描期间跨过世界刷新边界（比如 04:00）：前后两批数据不能混成一个周期。
  if snap.cyc_ok and scan_once_cycle and CYCLE_ID and CYCLE_ID~=scan_once_cycle then
    snap.cyc_ok=false
    snap.cyc_changed=true
    ctx.log(string.format('scan_once: 扫描期间周期 %s -> %s，本次结果标记为不可提交（cycle_ok=0）',
      tostring(scan_once_cycle),tostring(CYCLE_ID)))
  end
  -- 扫描开始后（拿到 acct/map 时）清空本图记忆，配合「整表刷新」重新建档
  if not scan_once_mem_cleared and acct and mapid then
    scan_once_mem_cleared=true
    local n=clear_egg_mem_scope()
    if n>0 then ctx.log('scan_once: 清空本图蛋记忆 '..n..' 条，开始重新建档') end
  end
  local el=clock-scan_once_start
  local phase=el<SCAN_ONCE_SCANNING and 'scanning' or 'settling'
  if phase~=scan_once_phase then
    scan_once_phase=phase
    scan_once_progress_at=-1
  end
  if scan_once_progress_at<0 or clock-scan_once_progress_at>=2 then
    scan_once_progress_at=clock
    local okc,cerr=pcall(scan_collect,g,ctx)
    if not okc then
      scan_once_ok=false
      scan_once_complete=false
      scan_once_error=tostring(cerr)
      ctx.log('scan_once: 中途收集失败 '..tostring(cerr))
    else
      scan_once_absorb_status()
      if not scan_collect_status.ok then
        ctx.log('scan_once: 中途采集不完整：'..tostring(scan_collect_status.error))
      end
    end
    scan_progress(ctx,g,phase)
  end
  if el>=SCAN_ONCE_SETTLE then
    scan_once_phase='collecting'
    scan_progress(ctx,g,'collecting')
    local ok,err=pcall(scan_collect,g,ctx)
    if not ok then
      scan_once_ok=false
      scan_once_complete=false
      scan_once_error=tostring(err)
      ctx.log('scan_once: 收集失败 '..tostring(err))
    else
      scan_once_absorb_status()
    end
    -- 严格判定：最后一帧看到了 obj31、却一个 obj3 外壳都没有 → 外壳没进 AOI，
    -- 无法判定谁可拾取。宁可让本次判为不完整（GUI 会拒绝覆盖蛋库），
    -- 也不能把空巢写进去、或者把真蛋全过滤掉。
    if ok and scan_last_cands>0 and scan_last_shells==0 then
      scan_once_ok=false
      scan_once_complete=false
      scan_once_error=string.format(
        '本次没有采集到任何 obj3 外壳（obj31=%d），无法判定蛋是否可拾取',scan_last_cands)
      ctx.log('scan_once: 失败：obj31='..scan_last_cands..' 但 obj3=0，外壳不在 AOI，拒绝提交')
    end
    -- 终帧复核：最后一帧时 AOI 仍处于放大状态，所以「最后一帧不在」就是
    -- 权威的消失判据。扫描中途短暂出现的实体（已拾取残留、加载占位）在这里
    -- 被清掉；只有采集本身成功（ok）时才敢用，采集失败时保留原结果。
    if ok and scan_last_frame then
      local dropped=0
      for id in pairs(scan_once_eggs) do
        if not scan_last_frame[id] then
          scan_once_eggs[id]=nil
          dropped=dropped+1
        end
      end
      if dropped>0 then
        scan_once_egg_total=scan_once_egg_total-dropped
        if scan_once_egg_total<0 then scan_once_egg_total=0 end
        ctx.log('scan_once: 终帧复核剔除 '..dropped..' 个只在扫描中途出现过的实体')
      end
    end
    local txt,n=scan_eggs_text()
    last_scan_eggs=txt
    ctx.write_state('scan-eggs.txt',txt)
    -- 宝箱终帧复核：最后一帧不在的直接丢掉（扫描期间被开启/被回收）
    if ok and chestScan.frame then
      for id in pairs(chestScan.list) do
        if not chestScan.frame[id] then chestScan.list[id]=nil end
      end
    end
    -- 并入累积表：宝箱点位固定、只刷新不搬家，多次扫描取并集才是全图。
    do
      local k=tostring(acct or '?')..'|'..tostring(mapid or '?')
      chestScan.mem[k]=chestScan.mem[k] or {}
      for id,c in pairs(chestScan.list) do chestScan.mem[k][id]=c end
    end
    local ctxt,cn=scan_chests_text()
    chestScan.text=ctxt
    ctx.write_state('scan-chests.txt',ctxt)
    ctx.log('scan_once: 收集完成 eggs='..n..' chests='..cn..' units='..scan_once_units)
    scan_once_restore(g,ctx)
    scan_once_finish(g,ctx)
  end
end

-- 单位表枚举缓存：反射枚举（get_Values/GetEnumerator/MoveNext/get_Current）是单次
-- 回调里最贵的部分。雷达原本每 0.25 秒全量枚举一遍，
-- 挂机时一次长 GC 就能把回调推过 AzurLua 的 100ms 预算（2026-12-06 05:05 实机
-- 就是被这个预算终止的）。现在改成「1 秒最多枚举一次，其余帧只用缓存坐标算距离」，
-- 反射调用降到 1/4，纯 Lua 计算只有几十条记录，代价可忽略。
-- 单位表缓存窗口（秒），直接内联省一个 local
local unit_cache={at=-999,items={},total=0,sample='',trunc=false}
-- 单位表快照的有效性（复审第 3 轮 P1）。两类情况必须分开：
--   · 枚举成功、只是当前没有符合条件的目标 → 可以推导「目标已被收集」
--   · 根本没拿到单位表（manager 缺失 / get_Values 不可用）→ 什么都不能推导
-- 而目标缺席会触发撤点与删单，不可逆，所以不能让空 items 冒充「空快照」。
-- （状态存在上面的 snap 表里；snapshot.txt 的写盘去重也在里面。）
-- 上一次雷达周期里，因为找不到 obj3 外壳 / 销毁倒计时为负 / spawner 属巢而被排除的数量
local egg_shell_skipped=0
local egg_cd_skipped=0
local egg_spawner_skipped=0

local function scan_units_raw(g,wt)
  if unit_cache.at>=-900 and (clock-unit_cache.at)<1.0 then
    -- 缓存里存的就是上一轮的状态：同一批数据，照用即可。
    snap.valid=(unit_cache.valid==true)
    snap.partial=(unit_cache.partial==true)
    snap.reason=unit_cache.reason
    return unit_cache
  end
  local items={}
  local wm
  local okw,w1=pcall(g.get,wt,'<WorldMapMgr>k__BackingField')
  if okw then wm=w1 end
  if not wm then
    local oki,inst=pcall(g.invoke,wt,'get_Instance',{})
    if oki and inst then
      local ok3,w2=pcall(g.get,inst,'<WorldMapMgr>k__BackingField')
      if ok3 then wm=w2 end
    end
  end
  -- 两种「不能拿缺席去做推断」的结局：
  --   invalid = 根本没枚举成功（manager / 枚举器 / 反射调用出问题）
  --   partial = 枚举撞上 20000 上限被截断，数据能显示但不能当「完整」
  -- 两者都不写 #snapshot=valid，都不允许 GUI 按缺席删蛋、不允许宝箱按缺席撤点。
  -- 而且**不缓存**（at=-999）：manager 往往只是切图瞬间不可用，下个 tick 就该重试。
  local function bad(reason,is_partial)
    snap.valid=false
    snap.partial=(is_partial==true)
    snap.reason=reason
    return {at=-999,items={},total=0,sample='',trunc=false,
            valid=false,partial=snap.partial,reason=reason}
  end
  if not wm then return bad('WorldMapMgr 不可用') end
  local okun,units=pcall(g.get,wm,'m_AllWorldMapUnits')
  if not okun or not units then return bad('m_AllWorldMapUnits 不可用') end
  -- 四个反射调用全部单独保护。任何一个抛异常都必须让**本轮**快照失效，
  -- 不能指望外层 pcall(scan_eggs) —— 那条路径会留下上一轮的 snap.valid=true。
  local okv,vals=pcall(g.invoke,units,'get_Values',{})
  if not okv or not vals then return bad('单位表 get_Values 不可用') end
  local oke,it=pcall(g.invoke,vals,'GetEnumerator',{})
  if not oke or not it then return bad('单位表 GetEnumerator 不可用') end
  local lim=0
  local truncated=false
  local samples={}
  while true do
    local okm,mv=pcall(g.invoke,it,'MoveNext',{})
    if not okm then return bad('MoveNext 抛异常') end
    if not mv then break end
    lim=lim+1
    if lim>SCAN_UNIT_MAX then
      lim=SCAN_UNIT_MAX
      truncated=true
      break
    end
    local okc,u=pcall(g.invoke,it,'get_Current',{})
    if not okc or u==nil then return bad('get_Current 抛异常或返回 nil') end
    local okt,obj=pcall(g.get,u,'ObjectType')
    if okt and obj~=nil and #samples<8 then samples[#samples+1]=tostring(obj) end
    -- obj33 必须过统一判据；这条路径 0.25s 跑一轮，不累计诊断计数。
    local take=okt and (obj==31 or obj==50 or obj==3)
    if okt and obj==33 then take=chest_match(g,u,obj,false) end
    if take then
      local x,y,z=vec3(g,g.get(u,'<BornPos>k__BackingField'))
      if x then
        local rec={obj=obj,x=x,y=y,z=z,
          id=tonumber(select(2,pcall(g.get,u,'<WorldMapId>k__BackingField')))}
        if obj==31 then
          -- 只有蛋要读这两个字段；obj3 数量是蛋的十倍以上，多读会拖慢雷达。
          local oks,sv=pcall(g.get,u,'<SpawnerId>k__BackingField')
          if oks and type(sv)=='number' then rec.spawner=sv end
          local okc2,cv=pcall(g.get,u,'m_DestroyCD')
          if okc2 and type(cv)=='number' then rec.cd=cv end
        end
        items[#items+1]=rec
      end
    end
  end
  -- 只有「MoveNext 正常返回 false」才算完整。撞到上限被截断是 partial：
  -- 数据仍可用于雷达显示，但**不是**完整快照，不能当缺席证据。
  unit_cache={at=clock,items=items,total=lim,sample=table.concat(samples,','),
              trunc=truncated,valid=(not truncated),partial=truncated,
              reason=truncated and string.format('枚举达到上限 %d，结果不完整',SCAN_UNIT_MAX) or nil}
  snap.valid=unit_cache.valid
  snap.partial=unit_cache.partial
  snap.reason=unit_cache.reason
  return unit_cache
end

local function scan_eggs(g,wt,py,px,pz,fx,fz,maxm)
  local c=scan_units_raw(g,wt)
  -- 先把 obj3（可交互外壳）位置收集起来；蛋必须能找到外壳才算"能捡"。
  -- 大型鸟窝没刷出可拾取物时没有外壳，雷达/eggs.txt 都不该把它当成蛋。
  local shells={}
  for _,u in ipairs(c.items) do
    if u.obj==3 then shells[#shells+1]=u end
  end
  local function has_shell(x,z)
    for _,s in ipairs(shells) do
      local dx,dz=s.x-x,s.z-z
      if math.sqrt(dx*dx+dz*dz)<=EGG_SHELL_RADIUS then return true end
    end
    return false
  end
  local eggs,kibos,chests={},{},{}
  -- 宝箱单独收一遍、不受 radar_max_m 限制：它要喂给地图（全 AOI 点位），
  -- 而不是只喂给悬浮窗的「最近几个」。刷新时间不做任何记录。
  for _,u in ipairs(c.items) do
    if u.obj==33 then
      local dh,ang=rel(px,pz,fx,fz,u.x,u.z)
      local dy=(u.y or py)-py
      local d3=math.sqrt(dh*dh+dy*dy)
      chests[#chests+1]={dist=d3,ang=ang,dy=dy,x=u.x,y=u.y or py,z=u.z,id=u.id}
    end
  end
  local no_shell=0
  local cd_skip=0
  local sp_skip=0
  -- 自保护：一个外壳都没看到时不做过滤（见 scan_collect 里的同款判断），
  -- 否则 eggs.txt 会被写成空，GUI 会以为蛋全没了而误删条目。
  local shell_filter=#shells>0
  for _,u in ipairs(c.items) do
    if u.obj==31 or u.obj==50 then
      local dh,ang=rel(px,pz,fx,fz,u.x,u.z)
      local dy=(u.y or py)-py
      local d3=math.sqrt(dh*dh+dy*dy)
      if d3<=maxm then
        local rec={dist=d3,ang=ang,dy=dy,x=u.x,y=u.y or py,z=u.z,id=u.id}
        if u.obj==31 then
          -- 空鸟窝：销毁倒计时为负，或由「巢」的 spawner 生成**且没有可交互外壳**。
          -- 只看 spawner 会误杀真蛋（与 scan_collect 同一处修正）：
          -- 2026-12-09 实测地图 101 的蛋 300031 有外壳、可拾取，SpawnerId 却是 550001。
          local empty=false
          if u.cd and u.cd<0 then empty=true; cd_skip=cd_skip+1 end
          if (not empty) and u.spawner and EGG_SPAWNER_DENY[u.spawner]
              and shell_filter and (not has_shell(u.x,u.z)) then
            empty=true; sp_skip=sp_skip+1
          end
          if empty then
            no_shell=no_shell+1
          elseif (not shell_filter) or has_shell(u.x,u.z) then
            eggs[#eggs+1]=rec
          else
            no_shell=no_shell+1
          end
        else
          kibos[#kibos+1]=rec
        end
      end
    end
  end
  egg_shell_skipped=no_shell
  egg_cd_skipped=cd_skip
  egg_spawner_skipped=sp_skip
  table.sort(eggs,function(p,q) return p.dist<q.dist end)
  table.sort(kibos,function(p,q) return p.dist<q.dist end)
  table.sort(chests,function(p,q) return p.dist<q.dist end)
  scan_unit_trunc=c.trunc
  egg_total=c.total
  egg_sample=c.sample
  return eggs,kibos,chests
end

local function tag_dy(dy)
  if dy>4 then return '上' end
  if dy<-4 then return '下' end
  return ''
end

-- checkbox 在 ini 里是 "true"/"false" 字符串，直接当条件会永远为真
local function on(v)
  if v==nil then return false end
  if v==true then return true end
  if type(v)=='number' then return v~=0 end
  if type(v)=='string' then
    local s=v:lower()
    return s=='true' or s=='1' or s=='on' or s=='yes'
  end
  return false
end

-- 这两个也用 wr 表存（主 chunk local 上限），字段：wr.tips_sig / wr.targets
-- 写盘去重缓存（正文 / 会话标签 / 滚动哈希）。合成一张表是因为 Lua 主 chunk
-- 有 200 个 local 的硬上限，加宝箱功能时已经撞过一次。
local wr={}
local unit_dump_tick=0
-- 会话或周期变了必须强制重写一次。否则正文不变时我们一直不写盘，
-- 文件里的 #session 会停在旧会话，GUI 会认为两份文件不属于同一会话而拒绝累计 dwell。
local function meta_key() return tostring(SESSION_ID)..'|'..tostring(CYCLE_ID) end
local interacts_acc=0
local player_acc=0
local units_acc=0
local last_px,last_pz=nil,nil

-- player.txt：给 GUI 一个不依赖 radar.txt 的坐标基准。
-- 每 0.5 秒最多写一次，内容不变不写盘。
-- 行1 = 玩家 x,z,y；行2 = 相机水平朝向 fx,fz（已归一化）。
local function write_player(ctx,g)
  local a,px,py,pz,fx,fz=base_frame(g,worldType)
  if not px then return end
  -- body 只含坐标，去重按 body；#session/#cycle/#updated 每次写入现取
  local body=string.format('%.2f,%.2f,%.2f\n%.4f,%.4f',px,pz,py or 0,fx or 0,fz or 1)
  local mk=meta_key()
  if body~=wr.player or mk~=wr.player_meta then
    wr.player=body
    wr.player_meta=mk
    ctx.write_state('player.txt',with_meta(body,g))
  end
end

-- 当前 tips 全量快照（id,x,y,z），供悬浮窗维护"历史目标库"。
-- 头行 #acct=<playerId> 让悬浮窗按账号隔离历史，切账号不会串。
-- 之所以不在这里做持久化：Lua 沙箱没有读文件接口，历史库由 radar.ps1 维护。
local function write_eggs(ctx,g,eggs)
  local rows={}
  for _,e in ipairs(eggs or {}) do
    if e.id and e.x then
      rows[#rows+1]=string.format('%s,%.1f,%.1f,%.1f',tostring(e.id),e.x,e.y or 0,e.z)
    end
  end
  local body=table.concat(rows,'\n')
  local mk=meta_key()
  -- 除了「内容变了」，每 1 秒也强制重写一次：读方要按 #updated 判断这份快照
  -- 还在不在更新。正文长期不变（比如这张图确实没有蛋）时如果不刷新，
  -- 读方会以为文件停了，从而永久放弃「按缺席删蛋」——那就等于功能失效。
  local force=(clock-(wr.eggs_at or 0))>=1.0
  if body~=wr.eggs or mk~=wr.eggs_meta or force then
    wr.eggs=body
    wr.eggs_meta=mk
    wr.eggs_at=clock
    -- #snapshot=valid 表示「这份内容来自一次成功的单位枚举」。
    ctx.write_state('eggs.txt',with_meta(body,g,{'#snapshot=valid'}))
  end
end

-- 当前 AOI 内的宝箱快照（id,x,z），供地图画紫色圆点。
-- 与 scan-chests.txt（扫描建库的全图清单）互补：这个只反映「此刻加载进视野的」。
local function write_chests(ctx,g,chests)
  local rows={}
  for _,e in ipairs(chests or {}) do
    if e.id and e.x then
      rows[#rows+1]=string.format('%d,%.1f,%.1f',e.id,e.x,e.z)
    end
  end
  local body=table.concat(rows,'\n')
  local mk=meta_key()
  -- 同 eggs.txt：每 1 秒至少重写一次，保证读方看到的 #updated 是新鲜的。
  local force=(clock-(wr.chest_at or 0))>=1.0
  if body~=wr.chest or mk~=wr.chest_meta or force then
    wr.chest=body
    wr.chest_meta=mk
    wr.chest_at=clock
    ctx.write_state('chests.txt',with_meta(body,g,{'#snapshot=valid'}))
  end
end

-- 快照有效性声明：state=valid|partial|invalid + reason。
--   valid   这一轮枚举完整成功 → 缺席可以当真
--   partial 撞到枚举上限被截断 → 可显示，但不得用于缺席推断
--   invalid 没枚举成功（manager / 反射 / 异常）→ 保留上一份数据，不得推断
-- 只在状态变化或每隔 5 秒写一次（读方按 #updated 判新鲜度，阈值 6 秒）。
local function write_snapshot(ctx,g)
  local state='valid'
  if not snap.valid then
    state=(snap.partial and 'partial') or 'invalid'
  end
  local reason=snap.valid and '' or tostring(snap.reason or 'unknown')
  local body=string.format('state=%s\nreason=%s',state,reason)
  local mk=meta_key()
  if body==snap.wr_body and mk==snap.wr_meta and (clock-snap.wr_at)<5 then return end
  snap.wr_body=body
  snap.wr_meta=mk
  snap.wr_at=clock
  ctx.write_state('snapshot.txt',with_meta(body,g))
end

-- 宝箱「已开启」判定（2026-12-07 实测时间线）：
--   t=78.50  交互点先消失（DefaultWorldInteractAction 没了）
--   t=78.75  实体从 m_AllWorldMapUnits 移除
-- 移除前 m_DestroyCD 一直是 -0.0183、m_Disposed=false、view/logic 都还是 true，
-- 也就是**实体字段上没有任何"已开启"的标记**，只能靠「消失 + 玩家当时在交互距离内」判定。
-- 走远导致的 AOI 卸载距离远大于 4 米（交互半径 3 米 + 1 米余量），不会误删。
-- 判定「这个点位已经没有实体了」的距离。
-- 4 米是交互半径 + 余量，但宝箱常被放在不起眼的角落，要求玩家精确走到那么近
-- 太难触发（用户实测反馈）。20 米内 AOI 必然已加载，箱子不在就是真的不在。
-- 配合 missNeed：连续几轮都看不到才认，避免进图/传送瞬间单位表没填满时误判。
chestScan.openR=20.0
chestScan.missNeed=3   -- 雷达 0.25 秒一轮 → 约 0.75 秒
-- 宝箱身份用坐标，不用 WorldMapId：id 是运行时分配的，重新登录会变，
-- 同一坐标会因此变成两条记录、开箱后旧 id 那条永远删不掉（BUG-062）。
-- 键统一为 "%.1f,%.1f"（与状态文件的小数位一致）。
chestScan.track=function(chests,px,pz)
  local cs=chestScan
  -- 账号 / 地图 变了才清空本会话的「已开启」记忆（宝箱是按 acct|map 归档的）。
  -- **不要**因为世界刷新周期变化就清：宝箱是玩家个人浮动刷新，
  -- 开过之后要等游戏自己刷回来（可能几天），再由后续扫描发现才恢复。
  local scope=string.format('%s|%s',tostring(acct or '?'),tostring(mapid or '?'))
  if cs.scope~=scope then
    cs.scope=scope
    cs.opened={}
    cs.seen={}
  end
  cs.seen=cs.seen or {}
  cs.opened=cs.opened or {}
  local cur={}
  cs.miss=cs.miss or {}
  for _,c in ipairs(chests or {}) do
    local k=string.format('%.1f,%.1f',c.x,c.z)
    cur[k]=c
    cs.seen[k]={id=c.id,x=c.x,z=c.z,at=clock}
    cs.miss[k]=nil
    -- 同一坐标重新出现 = 已经刷新重生了，撤销「已开启」标记
    if cs.opened[k] then cs.opened[k]=nil end
  end
  if px then
    for k,s in pairs(cs.seen) do
      if not cur[k] then
        local dx,dz=s.x-px,s.z-pz
        local d=math.sqrt(dx*dx+dz*dz)
        -- 判定距离 20 米（原 4 米）：宝箱常被设计在不起眼的角落，
        -- 要求玩家精确走到交互半径内才敢判「已经没了」太难触发。
        -- 20 米内 AOI 必然已加载（单位表覆盖远大于此），箱子不在就是真的不在。
        -- 但要**连续缺失几次**才算：进图/传送瞬间单位表可能还没填满，
        -- 单帧缺席不足以证明，一旦误判会把点位永久写进已开启表。
        if d<=cs.openR then
          local n=(cs.miss[k] or 0)+1
          cs.miss[k]=n
          if n>=cs.missNeed then
            cs.miss[k]=nil
            cs.seen[k]=nil
            cs.opened[k]={id=s.id,x=s.x,z=s.z,ts=clock}
          end
        else
          cs.miss[k]=nil
          cs.seen[k]=nil
        end
      end
    end
  end
end

-- 已开启清单：id,x,z。GUI / 地图据此把点位从列表和底图上撤掉。
chestScan.opened_text=''
chestScan.opened_body=function()
  local list={}
  for _k,v in pairs(chestScan.opened or {}) do
    list[#list+1]={id=v.id or 0,x=v.x,z=v.z}
  end
  table.sort(list,function(a,b) return a.id<b.id end)
  local rows={}
  for _,c in ipairs(list) do
    rows[#rows+1]=string.format('%d,%.1f,%.1f',c.id,c.x,c.z)
  end
  return table.concat(rows,'\n')
end

-- 安全取值：字段不存在 / 调用失败都只回 nil，不抛异常
local function sget(g,obj,field)
  if obj==nil then return nil end
  local ok,v=pcall(g.get,obj,field)
  if ok then return v end
  return nil
end

-- 交互组件 id（契约 §3 第 6 列 componentSid；1.4 起正名，旧文档误称 sId）。
-- 取值顺序**有意**把 componentSID 放最前：它比实例 <sId> 更稳定，
-- 且旧读方把它当 sId 用也不会崩（只是语义名不副实）。
-- 读不到 / 非法时回 0（契约要求十进制非负整数，负值与 NaN/Inf 一律视为未知）。
local function interact_sid(g,v)
  local data=sget(g,v,'m_Data')
  if data~=nil then
    local s=sget(g,data,'componentSID')
    if s==nil then s=sget(g,data,'componentSid') end
    if s==nil then s=sget(g,data,'<componentSID>k__BackingField') end
    if s==nil then s=sget(g,data,'<sId>k__BackingField') end
    if s==nil then s=sget(g,data,'sId') end
    local t=type(s)
    if t=='number' then
      if s==s and s~=math.huge and s~=-math.huge and s>=0 then return math.floor(s) end
    elseif t=='string' and s:match('^%d+$') then
      return s
    end
  end
  return 0
end

-- items.txt 契约排序：E→S→H（读方不依赖顺序，但写方保持稳定）
local KIND_RANK={E=1,S=2,H=3}

-- 按「类型+componentSid」聚合的结果落盘：类型,componentSid,数量,最近距离,最近x,最近z
-- 契约 §4（1.4 起把第 2 列正名为 componentSid，旧文档误称 sId）。
-- 实测 2026-12-05：每个交互点拿到的 componentSid 都不同，所以 count 恒为 1，
-- 这个文件目前等价于「按距离排序的交互物明细」；若将来同类共享同一个组件 id，
-- count 才会 >1 —— 写方两种都按通用逻辑处理，不做特判。
-- 由 write_interacts() 在同一帧末尾调用，避免重复遍历交互字典。
local function write_items(ctx,order)
  table.sort(order,function(p,q)
    if p.kind~=q.kind then return (KIND_RANK[p.kind] or 9)<(KIND_RANK[q.kind] or 9) end
    local pn,qn=type(p.sid)=='number',type(q.sid)=='number'
    if pn and qn then return p.sid<q.sid end
    if pn~=qn then return pn end
    return tostring(p.sid)<tostring(q.sid)
  end)
  local irows={}
  for _,grp in ipairs(order) do
    irows[#irows+1]=string.format('%s,%s,%d,%.0f,%.1f,%.1f',grp.kind,tostring(grp.sid),grp.n,grp.dist or 0,grp.x or 0,grp.z or 0)
  end
  local itxt=table.concat(irows,'\n')
  if itxt~=wr.items then
    wr.items=itxt
    ctx.write_state('items.txt',itxt)
  end
end

local function write_interacts(ctx,g)
  local okw,mgr=pcall(g.get,worldType,'<InteractMgr>k__BackingField')
  if not okw or not mgr then return end
  local dict=sget(g,mgr,'m_AllWorldInteracts')
  if not dict then return end
  local okv,vals=pcall(g.invoke,dict,'get_Values',{})
  if not okv or not vals then return end
  local oke,it=pcall(g.invoke,vals,'GetEnumerator',{})
  if not oke or not it then return end
  -- 玩家坐标整轮只取一次：同一帧内所有交互点用同一个基准
  local a0,px0,py0,pz0,fx0,fz0=base_frame(g,worldType)
  local rows={}
  local groups={}
  local order={}
  local n=0
  while n<500 do
    local okm,mv=pcall(g.invoke,it,'MoveNext',{})
    if not okm or not mv then break end
    n=n+1
    local v=select(2,pcall(g.invoke,it,'get_Current',{}))
    if v~=nil then
      local act=sget(g,v,'m_Action')
      local tn=act and tostring(act) or ''
      local kind=nil
      if tn:find('EggTakeup') then kind='E'
      elseif tn:find('SimpleCollection') then kind='S'
      elseif tn:find('HitCollection') then kind='H'
      end
      if kind then
        local f=sget(g,v,'m_WorldInteractField')
        local lp=f and sget(g,f,'m_LastPosition')
        local x=lp and sget(g,lp,'x')
        local z=lp and sget(g,lp,'z')
        if type(x)=='number' and type(z)=='number' then
          local sid=interact_sid(g,v)
          local dh,ang
          if px0 then
            dh,ang=rel(px0,pz0,fx0,fz0,x,z)
            rows[#rows+1]=string.format('%s,%.1f,%.1f,%.0f,%s,%s',kind,x,z,dh,dirword(ang),tostring(sid))
          else
            dh,ang=0,0
            rows[#rows+1]=string.format('%s,%.1f,%.1f,0,?,%s',kind,x,z,tostring(sid))
          end
          -- items.txt 聚合：按「类型+sId」分组，记录数量与该组最近的一条
          local gk=kind..'|'..tostring(sid)
          local grp=groups[gk]
          if not grp then
            grp={kind=kind,sid=sid,n=0,dist=nil,x=x,z=z}
            groups[gk]=grp
            order[#order+1]=grp
          end
          grp.n=grp.n+1
          if px0 then
            if grp.dist==nil or dh<grp.dist then
              grp.dist=dh; grp.x=x; grp.z=z
            end
          elseif grp.dist==nil then
            grp.dist=0; grp.x=x; grp.z=z
          end
        end
      end
    end
  end
  local txt=table.concat(rows,'\n')
  if txt~=wr.interacts then
    wr.interacts=txt
    ctx.write_state('interacts.txt',txt)
  end
  -- 契约：write_items() 在 write_interacts() 之后同帧写，按 E→S→H 再按 sId 升序
  write_items(ctx,order)
end

local function write_units(ctx,g)  local okw,wm=pcall(g.get,worldType,'<WorldMapMgr>k__BackingField')
  if not okw or not wm then return end
  local units=g.get(wm,'m_AllWorldMapUnits')
  if not units then return end
  local vals=g.invoke(units,'get_Values',{})
  local it=g.invoke(vals,'GetEnumerator',{})
  local ids={}
  -- 诊断：仅在 dump_units=true 时收集详情，每 6 次（约 30 秒）落一次盘
  local want=ctx.setting('dump_units',true) and true or false
  if want then unit_dump_tick=unit_dump_tick+1; if unit_dump_tick<6 then want=false end end
  local det={}
  local n=0
  local h=0
  local cur_err=false          -- 枚举中途反射失败：按「截断」上报，别当成完整
  while n<UNIT_MAX do
    local okm,mv=pcall(g.invoke,it,'MoveNext',{})
    if not okm or not mv then break end
    n=n+1
    local okc,u=pcall(g.invoke,it,'get_Current',{})
    if not okc then
      cur_err=true
      break
    end
    local id=tonumber(select(2,pcall(g.get,u,'<WorldMapId>k__BackingField')))
    if id then
      ids[#ids+1]=id
      -- 只拿 id 做哈希，避免每 5 秒拼 20000 行字符串
      -- 用「乘 131 + id，对 2^40 取模」的滚动哈希：中间值 < 2^53，
      -- 在任何数字表示下都不会丢整数精度（Lua 5.4 的 64 位整数溢出写法除外）。
      h=(h*131+(math.tointeger(id) or 0))%1099511628211
      if want then
        local ot=select(2,pcall(g.get,u,'ObjectType'))
        local bt=select(2,pcall(g.get,u,'<BasicType>k__BackingField'))
        local x,y,z=vec3(g,g.get(u,'<BornPos>k__BackingField'))
        if x then
          det[#det+1]=string.format('%d,%s,%s,%.1f,%.1f',id,tostring(ot or ''),tostring(bt or ''),x,z)
        end
      end
    end
  end
  -- 精确判断是「正好 20000 条」还是「还有第 20001 条被截断」
  local truncated=cur_err
  if n>=UNIT_MAX then
    local okm,mv=pcall(g.invoke,it,'MoveNext',{})
    if okm and mv then truncated=true end
  end
  if truncated and not unit_trunc_warned then
    unit_trunc_warned=true
    if cur_err then
      ctx.log('units: get_Current 反射异常，枚举中断（按截断处理）')
    else
      ctx.log('units 达到上限 '..UNIT_MAX..'，可能有截断')
    end
  elseif not truncated then
    unit_trunc_warned=false
  end
  if want then unit_dump_tick=0 end
  -- 只有 id 集合（顺序敏感）真的变化才 table.concat + 写盘
  if h~=wr.unit_hash or #ids~=wr.unit_count then
    wr.unit_hash=h;wr.unit_count=#ids
    local txt=table.concat(ids,'\n')
    if txt~=wr.unit_ids then
      wr.unit_ids=txt
      ctx.write_state('units.txt',txt)
    end
  end
  if want and #det>0 then
    local d='#id,objectType,basicType,x,z\n'..table.concat(det,'\n')
    if d~=wr.unit_detail then
      wr.unit_detail=d
      ctx.write_state('units-full.txt',d)
    end
  end
end

-- 1.0.2：幽灵目标过滤。
-- m_MainScreenTipsTargets 里除了真实目标，还会冒出只存活 1~2 帧的瞬态条目：
-- 04:00 全图刷新时服务器按「刷新槽位」下发目标，客户端在真正生成实体之前先写一条
-- tip（其 RefreshPosition 是配置里的刷新点，不是怪物实际位置）。如果该槽位最终
-- 生成失败（被占用 / 条件不满足 / 该点不是有效生成点），客户端立刻把 tip 移除。
-- update_radar 每 0.25 秒采样一次，正好撞上这一帧就会把它写进 targets.txt，
-- GUI 再当成真实奇波写进 known.json —— 地图上于是出现「并不存在」的点位。
-- 真实目标在 tips 里会持续几十秒到几分钟（玩家靠近后还会带上 EntityHandle），
-- 幽灵只活 1 帧，所以按「连续采样次数」就能干净地区分。
local TIPS_MIN_FRAMES=4          -- 0.25s/次 → 连续 1 秒都出现才算真实
local tips_frames={}             -- WorldMapId -> 连续被枚举到的采样次数
local tips_ghost_reported={}     -- 已提示过的幽灵 id，避免每帧刷日志

local function reset_tips_frames()
  tips_frames={}
  tips_ghost_reported={}
end

-- 返回：过滤后的列表（按距离重排，missing 在最后）、本帧判定为幽灵的 id 列表
local function filter_tips_ghost(list)
  local present={}
  for _,s in ipairs(list or {}) do
    if s.id then present[s.id]=s end
  end
  local ghosts={}
  for id,c in pairs(tips_frames) do
    if not present[id] then
      tips_frames[id]=nil
      -- 出现次数没到阈值就消失 = 瞬态幽灵，记一次日志即可
      if c<TIPS_MIN_FRAMES and not tips_ghost_reported[id] then
        tips_ghost_reported[id]=true
        ghosts[#ghosts+1]=tostring(id)
      end
    end
  end
  local out={}
  for id,s in pairs(present) do
    local c=(tips_frames[id] or 0)+1
    tips_frames[id]=c
    if c>=TIPS_MIN_FRAMES then
      out[#out+1]=s
      tips_ghost_reported[id]=nil
    end
  end
  -- pairs 顺序随机，这里必须重新排序（scan_special 原本已按距离排好）
  table.sort(out,function(a,b)
    if a.missing~=b.missing then return not a.missing end
    return (a.dist or 1e9)<(b.dist or 1e9)
  end)
  return out,ghosts
end

local function write_targets(ctx,g,spec)  local rows={}
  if acct then rows[#rows+1]='#acct='..tostring(acct) end
  if mapid then rows[#rows+1]='#map='..tostring(mapid) end
  for _,s in ipairs(spec or {}) do
    if not s.missing and s.x and s.z then
      rows[#rows+1]=string.format('%s,%.1f,%.1f,%.1f',tostring(s.id),s.x,s.y or 0,s.z)
    end
  end
  local body=table.concat(rows,'\n')
  local mk=meta_key()
  if body~=wr.targets or mk~=wr.targets_meta then
    wr.targets=body
    wr.targets_meta=mk
    ctx.write_state('targets.txt',with_meta(body,g))
  end
end
local function update_radar(ctx,g)
  local a,px,py,pz,fx,fz=base_frame(g,worldType)
  if not px then
    if dbg>=3 then dbg=0; ctx.log('radar: no frame') end
    return
  end
  local maxm=ctx.setting('radar_max_m',600)
  if type(maxm)~='number' or maxm<50 then maxm=600 end
  -- 一键建库期间临时放大蛋雷达距离，让 eggs.txt（地图/PS 的历史来源）逐个出现
  if scan_once_active() then maxm=SCAN_ONCE_EGG_MAXM end
  -- 0.5.26：切图/传送不再清空蛋记忆；记忆按 acct|map 隔离，
  -- 只有「minD<10 且从当前帧消失（确认已拾取）」才删单条。
  last_px,last_pz=px,pz
  local lines={}
  lines[#lines+1]=string.format('我 (%.0f,%.0f) y=%.0f f=(%.3f,%.3f)',px,pz,py,fx,fz)
  local pm=g.get(worldType,'<playerMgr>k__BackingField')
  local pu=pm and g.get(pm,'<myPlayerUnit>k__BackingField')
  local pd=pu and g.get(pu,'<playerData>k__BackingField')
  local newacct=pd and tonumber(select(2,pcall(g.get,pd,'<playerId>k__BackingField')))
  if newacct and newacct~=acct then
    acct=newacct
    wr.targets=''
    wr.tips_sig=''
    reset_tips_frames()
    ctx.log('account switch -> '..tostring(acct))
  end
  do
    local am=g.get(worldType,'<areaManager>k__BackingField')
    local st=am and g.get(am,'curAreaState')
    if st then
      local newmap=tonumber(select(2,pcall(g.get,st,'_sceneId')))
      if newmap and newmap~=mapid then
        -- 切图瞬间 tips 里可能还是上一张图的目标，直接写会造成串图
        map_switch_at=clock
        wr.tips_sig=''
        reset_tips_frames()
        ctx.log('map switch -> '..tostring(newmap)..'（2 秒内暂停 targets 写入）')
      end
      if newmap then mapid=newmap end
    end
  end
  local okS,spec=pcall(scan_special,g,worldType,py,px,pz,fx,fz)
  if map_switch_at and (clock - map_switch_at) < 2 then
    spec={}          -- 丢弃切图后 2 秒内的 tips（可能属于上一张图）
    okS=false
  end
  -- 1.0.2：丢弃瞬态幽灵目标（判定原理见 filter_tips_ghost 上方注释）
  if okS and spec then
    local ghosts
    spec,ghosts=filter_tips_ghost(spec)
    if ghosts and #ghosts>0 then
      table.sort(ghosts)
      ctx.log('tips 瞬态目标(幽灵)已忽略 id='..table.concat(ghosts,','))
    end
  end
  -- 用「没见过的新 state=0 目标」确认刷新周期切换
  if okS then
    local okco,coerr=pcall(cycle_observe,ctx,spec)
    if not okco and dbg>=5 then dbg=0; ctx.log('cycle_observe err '..tostring(coerr)) end
  end
  local vset={}
  local vraw=tostring(ctx.setting('verify_ids',''))
  for num in vraw:gmatch('%d+') do vset[tonumber(num)]=true end
  if okS and spec and #spec>1 then
    table.sort(spec,function(a,b)
      local av=vset[a.id] or false
      local bv=vset[b.id] or false
      if av~=bv then return av end
      return (a.dist or 1e9)<(b.dist or 1e9)
    end)
  end
  local sig=''
  for _,s in ipairs(spec or {}) do sig=sig..tostring(s.id)..',' end
  write_targets(ctx,g,spec)
  if sig~=wr.tips_sig then
    wr.tips_sig=sig
    local det={}
    for _,s in ipairs(spec or {}) do
      if s.missing then det[#det+1]=tostring(s.id)..'=?'
      else det[#det+1]=string.format('%s@%.0f,%.0f',tostring(s.id),s.x,s.z) end
    end
    ctx.log('tips n='..#(spec or {})..' ids='..sig..' pos='..table.concat(det,' '))
  end
  if okS and spec and #spec>0 then
    for _,s in ipairs(spec) do
      if s.missing then
        lines[#lines+1]=string.format('奇波 id=%s 坐标未知',tostring(s.id))
      else
        local mark=''
        if vset[s.id] then mark='待验 ' end
        lines[#lines+1]=string.format('奇波%s(%.0f,%.0f) %dm %s',mark,s.x,s.z,math.floor(s.dist+0.5),dirword(s.ang))
      end
    end
  else
    lines[#lines+1]='奇波 --'
  end
  -- 单位表采集：一帧只跑一次，蛋雷达与紫箱共用（复审第 3 轮 P1）。
  -- 「关掉蛋雷达」只应该影响蛋的显示与写盘，不能让紫箱拿到一份空快照——
  -- 空 chests 会被 chestScan.track 当成「刚看到的箱子都不见了」，
  -- 玩家恰好站在 4 米内就会被写成「已开启」，点位从此从地图上消失。
  local egg_radar_on=on(ctx.setting('egg_radar',true))
  local eggs={}
  local chests_now={}
  local ok2=false
  local snap_ok=false
  do
    local okc,e1,k1,c1=pcall(scan_eggs,g,worldType,py,px,pz,fx,fz,maxm)
    if okc then
      ok2=true
      eggs=e1 or {}
      chests_now=c1 or {}
      snap_ok=snap.valid
      if not egg_dbg_done then
        egg_dbg_done=true
        ctx.log('eggs n='..tostring(#eggs)..' total='..tostring(egg_total)..' max='..tostring(maxm)..' sample='..egg_sample)
      end
      if scan_unit_trunc and not scan_unit_trunc_warned then
        scan_unit_trunc_warned=true
        ctx.log('scan units 达到上限 '..SCAN_UNIT_MAX..'，可能有截断')
      elseif not scan_unit_trunc then
        scan_unit_trunc_warned=false
      end
      if egg_total~=last_egg_total then
        last_egg_total=egg_total
        ctx.log('scan units='..tostring(egg_total)..' eggs='..tostring(#eggs)
          ..' shell_skipped='..tostring(egg_shell_skipped))
      end
    elseif not egg_dbg_done then
      egg_dbg_done=true
      ctx.log('egg err '..tostring(e1))
    end
    if not okc then
      -- 采集整个抛异常：必须当场把本轮快照打成无效，
      -- 否则上一轮的 snap.valid=true 会活下来，write_snapshot 会继续写 valid。
      snap.valid=false
      snap.partial=false
      snap.reason='采集异常：'..tostring(e1)
    end
  end
  if (not ok2) or (not snap_ok) then
    local why=ok2 and tostring(snap.reason or '单位表不可用') or ('采集异常：'..tostring(snap.reason or '?'))
    if snap.told~=why then snap.told=why; ctx.log('采集无效：'..why..'（保留上一份快照，不据此删目标）') end
  elseif snap.told~=nil then
    snap.told=nil
    ctx.log('采集恢复有效')
  end
  write_snapshot(ctx,g)

  -- 蛋的权威数据（eggs.txt）与「悬浮窗是否显示蛋」解耦（复审 P1-B）。
  -- 关掉蛋雷达只是不想在悬浮窗里看到蛋，不该让 eggs.txt 停止更新——
  -- 一旦停下，GUI 手里的旧列表就会变成「这些蛋现在都不在」的伪证据。
  if snap_ok then
    write_eggs(ctx,g,eggs)
  end

  if not egg_radar_on then
    lines[#lines+1]='蛋雷达已关闭'
  elseif not ok2 then
    lines[#lines+1]='蛋 --（采集异常，保留上次数据）'
  elseif snap.partial then
    lines[#lines+1]='蛋 --（枚举被截断，已暂停删除判定）'
  elseif not snap_ok then
    lines[#lines+1]=string.format('蛋 --（采集无效：%s，保留上次数据）',
      tostring(snap.reason or '单位表不可用'))
  else
    local merged={}
    for _,t in ipairs(eggs) do merged[#merged+1]=t end
    -- 走到这里已经保证「本轮枚举成功且有效」，所以「这一帧没看到」
    -- 才可以解释成「蛋已被拾取」。复审 P2-4 只挡住了 pcall 异常，
    -- 挡不住「函数正常返回但底层没枚举」——那种情况由上面的 snap_ok 拦下。
    do
      local cur_a=tostring(acct or '?')
      local cur_m=tostring(mapid or '?')
      local seen={}
      for _,t in ipairs(eggs) do
        local k=string.format('%s|%s|%.1f,%.1f',cur_a,cur_m,t.x,t.z)
        seen[k]=true
        local e=egg_mem[k]
        if not e then
          e={x=t.x,y=t.y,z=t.z,a=cur_a,m=cur_m,minD=1e9}
          egg_mem[k]=e
        end
        e.x=t.x; e.y=t.y; e.z=t.z
        if px then
          local dh=rel(px,pz,fx,fz,t.x,t.z)
          if dh<e.minD then e.minD=dh end
        end
      end
      for k,m in pairs(egg_mem) do
        -- 只显示当前账号 + 当前地图的记忆，切图/切号不串库
        if not seen[k] and m.a==cur_a and m.m==cur_m then
          if m.minD<10 then
            -- 曾经靠到 10m 内且已从当前帧消失 = 确认已拾取，删单条
            egg_mem[k]=nil
          else
            local dh,ang=rel(px,pz,fx,fz,m.x,m.z)
            local dy=m.y-py
            local d3=math.sqrt(dh*dh+dy*dy)
            if d3<=maxm then
              merged[#merged+1]={dist=d3,ang=ang,dy=dy,x=m.x,y=m.y,z=m.z,mem=true}
            end
          end
        end
      end
    end
    table.sort(merged,function(p,q) return p.dist<q.dist end)
    if #merged==0 then
      lines[#lines+1]='蛋 --'
    else
      local show=#merged
      local rest=0
      if show>5 then show=4; rest=#merged-4 end
      for i=1,show do
        local t=merged[i]
        local suf=t.mem and ' 记忆' or ''
        if t.x then lines[#lines+1]=string.format('蛋 (%.0f,%.0f) %dm %s%s%s', t.x, t.z, math.floor(t.dist+0.5), dirword(t.ang), tag_dy(t.dy), suf) else lines[#lines+1]=string.format('蛋 %dm %s%s%s', math.floor(t.dist+0.5), dirword(t.ang), tag_dy(t.dy), suf) end
      end
      if rest>0 then
        lines[#lines+1]=string.format('另有 %d 个蛋', rest)
      end
    end
  end
  -- 紫色宝箱：采集与蛋雷达解耦（跟蛋雷达开关无关），
  -- 但只有「本轮枚举有效」时才允许写快照、才允许按缺席推断开启。
  -- 只列最近 4 个，避免悬浮窗被 17 个点位撑高。
  do
    if ok2 and snap_ok then
      write_chests(ctx,g,chests_now)
      chestScan.track(chests_now,px,pz)
    end
    local obody=chestScan.opened_body()
    -- 除了正文变化，会话/周期/账号/地图变化也要重写一次：
    -- 否则 mod 重载后 opened 表是空的、正文也空，会被去重逻辑跳过，
    -- 磁盘上留着的仍是**上一个会话**的开启记录（GUI 会当成当前会话的）。
    local omk=meta_key()..'|'..tostring(acct or '?')..'|'..tostring(mapid or '?')
    if obody~=chestScan.opened_text or omk~=chestScan.opened_meta then
      chestScan.opened_text=obody
      chestScan.opened_meta=omk
      ctx.write_state('chests-opened.txt',with_meta(obody,g))
    end
    if (not ok2) or (not snap_ok) then
      if snap.partial then
        lines[#lines+1]='紫箱 --（枚举被截断，点位未更新）'
      else
        lines[#lines+1]='紫箱 --（采集无效，点位未更新）'
      end
    elseif #chests_now==0 then
      lines[#lines+1]='紫箱 --'
    else
      local show=#chests_now
      local rest=0
      if show>4 then show=3; rest=#chests_now-3 end
      for i=1,show do
        local t=chests_now[i]
        lines[#lines+1]=string.format('紫箱 (%.0f,%.0f) %dm %s%s',
          t.x,t.z,math.floor(t.dist+0.5),dirword(t.ang),tag_dy(t.dy))
      end
      if rest>0 then lines[#lines+1]=string.format('另有 %d 个紫箱',rest) end
    end
  end
  local txt=table.concat(lines,'\n')
  if txt~=last_radar then
    last_radar=txt
    ctx.write_state('radar.txt',txt)
    ctx.report('active',txt)
  end
end

-- ---------------- 回调预算保护 / 阶段计时（2026-12-06 热修） ----------------
-- AzurLua 对每次 Lua 回调有 100ms 执行预算，超时抛
--   "Lua callback exceeded its 100 ms execution budget"
-- 这个错误如果逃出回调，加载器会把整个运行时标记 FAILED，mod 停止 tick、心跳冻结，
-- GUI/地图只能显示「数据过期」。2026-12-06 05:05:42 就是这样挂掉的；同日志
-- 2026-12-05 20:50 也出现过一次，但那次在 pcall(write_units) 里，被兜住后继续活了 8 小时。
-- 所以：① 每个回调外层都 pcall；② 每个阶段单独 pcall + 计时，超过 30ms 限频记一条，
-- 用来定位到底是谁在吃预算。
local perf_fn = (type(os)=='table' and type(os.clock)=='function') and os.clock or nil
local PERF_SLOW_MS = 30
local perf_at = {}
local stage_err_at = {}
local tick_err_at = -999

local function perf_log(ctx,name,ms)
  if ms<PERF_SLOW_MS then return end
  local last=perf_at[name]
  if last and clock-last<5 then return end
  perf_at[name]=clock
  pcall(ctx.log,string.format('perf %s %.0fms（回调预算 100ms）',name,ms))
end

-- 阶段异常：一定要留痕（10 秒最多一条），否则「被兜住」等于静默降级
local function log_stage_err(ctx,name,err)
  local last=stage_err_at[name]
  if last and clock-last<10 then return end
  stage_err_at[name]=clock
  pcall(ctx.log,string.format('%s err %s（已兜住，继续下一帧）',name,tostring(err)))
end

-- 统一入口：pcall 兜住 + 记录耗时；返回 (ok, 第一个返回值)
local function perf_call(ctx,name,fn,...)
  if not perf_fn then
    local ok,r=pcall(fn,...)
    return ok,r
  end
  local t0=perf_fn()
  local ok,r=pcall(fn,...)
  perf_log(ctx,name,(perf_fn()-t0)*1000)
  return ok,r
end

-- 同上，但保留被调函数的全部返回值（apply_hud 会返回 meters,hud 两个）
local function perf_call2(ctx,name,fn,...)
  if not perf_fn then
    return pcall(fn,...)
  end
  local t0=perf_fn()
  local packed=table.pack(pcall(fn,...))
  perf_log(ctx,name,(perf_fn()-t0)*1000)
  return table.unpack(packed,1,packed.n)
end

local function on_start_impl(ctx)
  worldType=nil;applied=false;records={};elapsed=0;radar_elapsed=0;last_radar='';dbg=0
  egg_dbg_done=false;egg_total=0;egg_mem={};clock=0;last_egg_total=-1
  scan_mgr=nil;scan_orig=nil;aoi_type=nil;aoi_orig=nil
  -- 单位枚举缓存 / 计时状态跨会话清零（clock 归零后旧缓存的时间戳会失效）
  unit_cache={at=-999,items={},total=0,sample='',trunc=false}
  perf_at={};stage_err_at={};tick_err_at=-999;tick_err_n=0
  trace={};trace_sig='';trace_acc=0;trace_bytes=0;trace_fields=nil
  wr.items='';wr.player='';interacts_acc=0;player_acc=0
  wr.player_meta='';wr.eggs_meta='';wr.targets_meta=''
  last_scan_log='';last_scan_clamp=nil;last_aoi_log='';last_aoi_clamp=nil
  wr.unit_hash=0;wr.unit_count=0;unit_trunc_warned=false
  scan_unit_trunc=false;scan_unit_trunc_warned=false
  last_hud_log='';last_hud_clamp=nil
  scan_once_phase='idle';scan_once_start=0;scan_once_id=nil;scan_once_aoi_orig=nil;scan_once_aoi_touched=false
  scan_once_restore_retry_at=-1;param_warn_last={}
  scan_once_progress_at=-1;scan_once_eggs={};scan_hits={};scan_once_egg_total=0;scan_once_units=0
  scan_once_ok=true;last_scan_eggs='';chestScan.text='';scan_once_mem_cleared=false;scan_key_prev=false
  -- / 跨会话不能残留「上一条命」的完整性与参数快照
  scan_once_complete=true;scan_once_truncated=false;scan_once_aoi_applied=true
  scan_once_restore_ok=true;scan_once_error=nil
  scan_collect_status={ok=true,complete=true,truncated=false,error=nil}
  param_applied={}
  param_conflict={}
  -- 每次加载 mod 都是新会话；周期在第一次 cycle_tick 时确定
  SESSION_ID=new_session_id(ctx.game);CYCLE_ID=nil;CYCLE_DAY=nil;beat_at=0
  ctx.log('kibo.hudrange '..VER..' start')
end

function mod.on_start(ctx)
  local ok,err=pcall(on_start_impl,ctx)
  if not ok then pcall(ctx.log,'on_start 已兜住：'..tostring(err)) end
end

local function on_tick_impl(ctx,dt)
  if not ctx.world_ready() then
    wr_dbg=(wr_dbg or 0)+math.min(dt,1)
    if wr_dbg>5 then wr_dbg=0; ctx.log('world not ready') end
    return
  end
  local step=math.min(dt,1)
  elapsed=elapsed+step
  radar_elapsed=radar_elapsed+step
  dbg=dbg+step
  clock=clock+step
  local g=ctx.game
  worldType=worldType or g.find('Lens.Gameplay.Modules.Azur','AzurWorld')
  if not worldType then return end

  -- 确定刷新周期 + 每 2 秒写心跳（地图/GUI 靠它判活）
  local okc,cerr=perf_call(ctx,'cycle_tick',cycle_tick,ctx,g)
  if not okc and dbg>=5 then dbg=0; ctx.log('cycle_tick err '..tostring(cerr)) end
  local okb,berr=perf_call(ctx,'write_heartbeat',write_heartbeat,ctx,g)
  if not okb and dbg>=5 then dbg=0; ctx.log('heartbeat err '..tostring(berr)) end

  -- 建库 AOI 还原失败时每秒最多重试一次（不活跃扫描时才重试）
  local okr,rerr=perf_call(ctx,'scan_once_retry_restore',scan_once_retry_restore,ctx,g)
  if not okr and dbg>=5 then dbg=0; ctx.log('scan_once 还原重试 err '..tostring(rerr)) end

  trace_acc=trace_acc+math.min(dt,1)
  if trace_acc>=0.1 then
    trace_acc=0
    local okt,terr=perf_call(ctx,'trace_tips',trace_tips,ctx,g)
    if not okt and dbg>=5 then dbg=0; ctx.log('trace err '..tostring(terr)) end
  end

  interacts_acc=interacts_acc+math.min(dt,1)
  if interacts_acc>=2 then
    interacts_acc=0
    local oki,ierr=perf_call(ctx,'write_interacts',write_interacts,ctx,g)
    if not oki then ctx.log('interacts err '..tostring(ierr)) end
  end

  player_acc=player_acc+math.min(dt,1)
  if player_acc>=0.5 then
    player_acc=0
    local okp,perr=perf_call(ctx,'write_player',write_player,ctx,g)
    if not okp and dbg>=5 then dbg=0; ctx.log('player err '..tostring(perr)) end
  end

  units_acc=units_acc+math.min(dt,1)
  if units_acc>=10 then
    units_acc=0
    local oku,uerr=perf_call(ctx,'write_units',write_units,ctx,g)
    if not oku then ctx.log('units err '..tostring(uerr)) end
  end

  if elapsed>=0.4 then
    elapsed=0
    -- apply_* 是每 0.4 秒一次的反射读写，以前没包 pcall：一次长 GC 让其中任何一个
    -- 超 100ms，错误就会逃出 on_tick，整个运行时被判 FAILED（12-06 事故）。
    local okh,hres,hud=perf_call2(ctx,'apply_hud',apply_hud,g,ctx)
    local meters=okh and hres or nil
    if not okh then
      hud=nil
      log_stage_err(ctx,'apply_hud',hres)
    end
    local oks,sres=perf_call(ctx,'apply_scan',apply_scan,g,ctx)
    local scan=oks and sres or nil
    if not oks then log_stage_err(ctx,'apply_scan',sres) end
    -- 建库期间 AOI 由 scan_once 独占，避免被 apply_aoi 每 0.4 秒改回去
    local pct
    if not scan_once_active() then
      local okp2,pres=perf_call(ctx,'apply_aoi',apply_aoi,g,ctx)
      pct=okp2 and pres or nil
      if not okp2 then log_stage_err(ctx,'apply_aoi',pres) end
    end
    if not applied and meters then
      applied=true
      local msg='特殊奇波 '..tostring(meters)..' 米'
      if scan then msg=msg..'；扫描 '..tostring(scan)..' 米' end
      if pct then msg=msg..'；AOI '..tostring(pct)..'%' end
      if hud then msg=msg..'；HUD '..tostring(hud)..' 米' end
      ctx.log('kibo.hudrange active | '..msg)
      pcall(ctx.report,'active',msg)
    end
  end

  -- 扫描建库热键（scan_key，默认 120=F9，0=禁用）：只在上升沿触发，扫描中忽略
  do
    local sk=ctx.setting('scan_key',120)
    if type(sk)=='number' then sk=math.floor(sk) else sk=120 end
    if sk<0 then sk=0 end
    if sk>255 then sk=255 end
    if sk>0 then
      local okk,kd=pcall(ctx.key_down,sk)
      -- 兼容 true/false 与 0/1 两种返回
      local down=(okk and kd and kd~=0) or false
      if down and not scan_key_prev then
        local okb2,bstart=pcall(scan_once_begin,ctx,g)
        if not okb2 then
          ctx.log('scan_once 热键触发异常 '..tostring(bstart))
        elseif bstart then
          ctx.log('scan_once: 热键 VK='..sk..' 触发建库')
        else
          ctx.log('scan_once: 扫描进行中，忽略热键 VK='..sk)
        end
      end
      scan_key_prev=down
    else
      scan_key_prev=false
    end
  end

  local okS,serr=perf_call(ctx,'scan_once_tick',scan_once_tick,ctx,g)
  if not okS and dbg>=5 then dbg=0; ctx.log('scan_once err '..tostring(serr)) end

  if radar_elapsed>=0.25 then
    radar_elapsed=0
    local ok,err=perf_call(ctx,'update_radar',update_radar,ctx,g)
    if not ok then
      if dbg>=5 then dbg=0; ctx.log('radar err '..tostring(err)) end
    end
  end
end

-- 外层兜底：任何 Lua 错误（含 100ms 预算超时）都只能丢这一帧，不能逃出回调。
-- 2026-12-06 05:05 就是错误逃出 on_tick 导致 [runtime] FAILED、心跳冻结。
function mod.on_tick(ctx,dt)
  local ok,err=pcall(on_tick_impl,ctx,dt)
  if not ok then
    tick_err_n=(tick_err_n or 0)+1
    if clock-tick_err_at>=5 then
      tick_err_at=clock
      pcall(ctx.log,'on_tick 已兜住（丢这一帧，运行时继续）：'..tostring(err))
    end
  end
end

local function on_stop_impl(ctx)
  local g=ctx.game
  -- 逐个还原 + 读回验证。每一项都独立 pcall，任何一项失败都不提前 return；
  -- 也不再拿 100.0 / 1.0 / 1225 之类猜测值兜底（orig=nil 一律跳过）。
  -- 结局四态分别计数：停在「未知」上不能谎报成成功（复审 P1-1）。
  local stop_ok,stop_fail,stop_conflict,stop_unknown=0,0,0,0
  local unknown_labels={}
  local function stop_restore(label,read_fn,write_fn,orig)
    if orig==nil then return end
    local res
    local ok,err=pcall(function()
      local r=param_restore(ctx,label,read_fn,write_fn,orig)
      res=r
      if r==true then
        stop_ok=stop_ok+1
      elseif r=='conflict' then
        stop_conflict=stop_conflict+1
        pcall(ctx.log,label..': 其他 mod 已修改该参数，保留对方值（不回写）')
      elseif r=='unknown' then
        stop_unknown=stop_unknown+1
        unknown_labels[#unknown_labels+1]=label
        pcall(ctx.log,label..': 恢复状态未知（当前值读不到），已放弃写回')
      else
        stop_fail=stop_fail+1
        pcall(ctx.log,label..': 还原失败，参数可能仍被修改')
      end
    end)
    if not ok then
      stop_fail=stop_fail+1
      pcall(ctx.log,label..': 还原时异常 '..tostring(err))
    end
  end
  for _,r in pairs(records) do
    local tag=tostring(r.key or '?')
    stop_restore('HUD外部距离#'..tag,
      function() return g.get(r.obj,'m_MainScreenOuterDistanceSqr') end,
      function(v) return g.set(r.obj,'m_MainScreenOuterDistanceSqr',v) end,
      r.outer)
    stop_restore('HUD提示距离#'..tag,
      function() return g.get(r.obj,'m_MainScreenHudDistanceSqr') end,
      function(v) return g.set(r.obj,'m_MainScreenHudDistanceSqr',v) end,
      r.hud)
  end
  if scan_mgr then
    pcall(g.invoke,scan_mgr,'ClearScanConfigOverride',{})
    stop_restore('扫描范围',
      function()
        local ok,data=pcall(g.get,scan_mgr,'m_DefaultScanData')
        if not ok or not data then return nil end
        return g.get(data,'range')
      end,
      function(v)
        local ok,data=pcall(g.get,scan_mgr,'m_DefaultScanData')
        if not ok or not data then error('m_DefaultScanData 不可用') end
        local okr=pcall(g.set,data,'range',v)
        if not okr then error('写 range 失败') end
        g.set(scan_mgr,'m_DefaultScanData',data)
      end,
      scan_orig)
  end
  -- 一键建库中途被停用：还原到最早的 AOI 原值（aoi_orig = 正式配置首次写入前的游戏值；
  -- 没有才退回 scan_once_aoi_orig）。旧版在 aoi_pct 生效时会把 pct/100 当成原值留下。
  if aoi_type then
    local target=aoi_orig or scan_once_aoi_orig
    stop_restore('AOI缩放',
      function() return g.get(aoi_type,'s_AOIRangeScale') end,
      function(v) return g.set(aoi_type,'s_AOIRangeScale',v) end,
      target)
    if scan_once_aoi_touched then
      ctx.log(string.format('scan_once: 中断，AOI 还原目标 %s',
        target and string.format('%.2f',target) or '（无快照，跳过）'))
    end
  elseif scan_once_aoi_touched then
    ctx.log('scan_once: 中断，但没有 AOI 原值快照，跳过还原（不写猜测值）')
  end
  if scan_once_aoi_touched and scan_once_active() then
    local el=clock-scan_once_start
    if el<0 then el=0 end
    pcall(ctx.write_state,'scan-progress.txt',string.format(
      'phase=aborted\nelapsed=%.1f\neggs=%d\nunits=%d\nscan_id=%s\nscan_once=1\n',
      el,scan_once_egg_total,scan_once_units,scan_once_id or '?'))
    scan_once_phase='aborted'
  end
  -- 恢复结算：四态各自计数，绝不把「未知」记成成功（复审 P1-1）。
  -- 只有全部成功时才是一条安静的成功日志；否则把建议一并写出来。
  if stop_ok+stop_fail+stop_conflict+stop_unknown>0 then
    pcall(ctx.log,string.format('参数恢复: 成功 %d / 失败 %d / 冲突保留 %d / 状态未知 %d',
      stop_ok,stop_fail,stop_conflict,stop_unknown))
    if stop_fail+stop_unknown>0 then
      local bad={}
      for _,l in ipairs(unknown_labels) do bad[#bad+1]=l end
      local hint=#bad>0 and ('（未知项：'..table.concat(bad,'、')..'）') or ''
      pcall(ctx.log,'参数恢复未验证完成'..hint..'：建议重启游戏或重新加载本 mod，让游戏重置这些参数')
    end
  end
  scan_once_aoi_touched=false
  records={};applied=false;scan_mgr=nil;scan_orig=nil;aoi_type=nil;aoi_orig=nil
  param_conflict={}
  -- 会话归档：新会话会从头重写 tips-trace.txt，这里把整段日志另存一份，
  -- 避免重载 mod 后上一段（比如 04:00 全图刷新）的记录被冲掉。
  if #trace>0 then
    local unix_ms=wall_now(g)
    local stamp=unix_ms and string.format('%d',math.floor(unix_ms)) or 'session'
    pcall(ctx.write_state,'tips-trace-'..stamp..'.log',table.concat(trace,'\n'))
    trace={};trace_sig='';trace_bytes=0
  end
  ctx.write_state('radar.txt','stopped')
  return true
end

function mod.on_stop(ctx)
  local ok,err=pcall(on_stop_impl,ctx)
  if not ok then pcall(ctx.log,'on_stop 已兜住：'..tostring(err)) end
  return true
end

return mod
