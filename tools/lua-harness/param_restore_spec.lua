-- P1-1 回归脚手架：验证 param_restore 在「当前值读不到」时绝不写回。
--
-- 为什么要有这个文件：离线自测（tools/selftest.py）是纯 Python，跑不到 Lua 分支；
-- 而这一条正是上一轮审查 P1-1 指出的问题。这里用假游戏对象驱动**真实**的
-- on_start / on_tick / on_stop，不复制、不重写被测代码。
--
-- 用法见同目录 run_param_restore.py（需要 lupa）。
return function(src)
  local chunk = assert(load(src, 'main.lua'))

  -- 搭一个最小假游戏：只有一个 AOI 单例 + 可切换的读取故障开关。
  -- kibo 在 apply_aoi 里读 ctx.setting('aoi_pct')、读写 s_AOIRangeScale，
  -- 这是最容易造出「未知当前值」的路径，所以拿它当被测样本。
  local function build()
    local env = { scale = 1.0, log = {}, writes = {}, read_fail = false }
    local G = {}
    G.find = function(scope, name)
      if name == 'WorldAOIMgr' then return 'AOI_TYPE' end
      return {}
    end
    G.get = function(obj, field)
      if obj == 'AOI_TYPE' and field == 's_AOIRangeScale' then
        if env.read_fail then error('模拟读取失败') end
        return env.scale
      end
      return nil
    end
    G.set = function(obj, field, v)
      if obj == 'AOI_TYPE' and field == 's_AOIRangeScale' then
        env.scale = v
        env.writes[#env.writes + 1] = v
        return true
      end
      return false
    end
    G.invoke = function() return nil end

    local ctx = { game = G }
    ctx.log = function(m) env.log[#env.log + 1] = tostring(m) end
    ctx.setting = function(key, def)
      if key == 'aoi_pct' then return 150 end
      return def
    end
    ctx.write_state = function() return true end
    ctx.report = function() return true end
    ctx.key_down = function() return false end
    ctx.world_ready = function() return true end
    env.ctx = ctx
    return env, chunk()
  end

  local function said(env, needle)
    for _, l in ipairs(env.log) do
      if l:find(needle, 1, true) then return true end
    end
    return false
  end

  local out = {}

  -- A：写入成功后读取故障 → 一次都不能写回，值必须保持我们写进去的那个
  do
    local env, mod = build()
    mod.on_start(env.ctx)
    mod.on_tick(env.ctx, 0.5)
    mod.on_tick(env.ctx, 0.5)
    local applied = env.scale
    env.read_fail = true
    local n0 = #env.writes
    mod.on_stop(env.ctx)
    out.A = {
      applied = applied, final = env.scale, writes = #env.writes - n0,
      says_unknown = said(env, '当前值未知'),
      says_summary_unknown = said(env, '状态未知'),
      logs = env.log,
    }
  end

  -- B：值被第三方改成 1.2 → 终态冲突，不覆盖
  do
    local env, mod = build()
    mod.on_start(env.ctx)
    mod.on_tick(env.ctx, 0.5)
    mod.on_tick(env.ctx, 0.5)
    local applied = env.scale
    env.scale = 1.2
    local n0 = #env.writes
    mod.on_stop(env.ctx)
    out.B = {
      applied = applied, final = env.scale, writes = #env.writes - n0,
      says_conflict = said(env, '终态冲突') or said(env, '其他 mod'),
      logs = env.log,
    }
  end

  -- C：一切正常 → 还原到原值 1.0
  do
    local env, mod = build()
    mod.on_start(env.ctx)
    mod.on_tick(env.ctx, 0.5)
    mod.on_tick(env.ctx, 0.5)
    local applied = env.scale
    mod.on_stop(env.ctx)
    local wrote_orig = false
    for _, v in ipairs(env.writes) do
      if math.abs(v - 1.0) < 1e-6 then wrote_orig = true end
    end
    out.C = {
      applied = applied, final = env.scale, wrote_orig = wrote_orig,
      says_ok = said(env, '参数恢复: 成功 1'),
      logs = env.log,
    }
  end

  return out
end
