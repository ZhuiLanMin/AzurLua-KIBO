-- 复审第 3 轮两个 P1 的回归：用假游戏驱动真实的 on_start / on_tick。
--
--   A) 单位表不可用（WorldMapMgr 缺失）时，紫箱「消失」不能被当成「已开启」
--   B) 关闭 egg_radar 时，紫箱采集不能被一起跳过（空快照 → 误判开启）
--   C) 对照：箱子真的从单位表消失时才应该写已开启
--
-- 三个场景都走真实代码路径，不复制被测逻辑。C 必须通过，否则说明假环境没搭好，
-- A/B 的「空」就没有意义。
return function(src)
  local chunk = assert(load(src, 'main.lua'))
  -- Lua 5.2+ 把 unpack 挪进了 table.unpack；lupa 可能是 5.3/5.4
  local upack = table.unpack or unpack

  local function chest_unit(id, x, z)
    return {
      __unit = true, ot = 33, id = id,
      pos = { x = x, y = 0, z = z },
      cdc = { __cdc = true, blueprintId = 300205 },
      spawner = 50062,
    }
  end

  local function build()
    local env = {
      writes = {}, log = {}, units = {}, has_mgr = true, egg_radar = true,
      px = 110, pz = 100, py = 0, throw_in = nil,
    }
    local WT = { __t = 'WT' }
    local AOI = { __t = 'AOI' }
    local SNAP = { __t = 'SNAP' }
    local D0 = { __t = 'D0' }
    local POS = { x = env.px, y = env.py, z = env.pz }
    local FWD = { x = 0, y = 0, z = 1 }
    local WM = { __t = 'WM' }
    local UNITS = { __t = 'UNITS' }

    local function vals_for(list)
      return {
        GetEnumerator = function()
          local i = 0
          return {
            MoveNext = function()
              i = i + 1
              return i <= #list
            end,
            get_Current = function() return list[i] end,
          }
        end,
      }
    end

    local G = {}
    G.find = function(scope, name)
      if name == 'WorldAOIMgr' then return 'AOI_TYPE' end
      return WT
    end
    G.get = function(obj, field)
      if obj == WT then
        if field == '<WorldMapMgr>k__BackingField' then
          if not env.has_mgr then return nil end
          return WM
        end
        if field == '<AOI>k__BackingField' then return AOI end
        return nil
      end
      if obj == 'AOI_TYPE' and field == 's_AOIRangeScale' then return 1.0 end
      if obj == AOI and field == 'm_CameraViewSnapshot' then return SNAP end
      if obj == SNAP and field == 'm_Data0' then return D0 end
      if obj == D0 then
        if field == 'camPos' then return POS end
        if field == 'camForward' then return FWD end
        return nil
      end
      if obj == WM and field == 'm_AllWorldMapUnits' then
        if not env.has_mgr then return nil end
        return UNITS
      end
      if type(obj) == 'table' then
        if obj.__cdc and field == 'blueprintId' then return obj.blueprintId end
        if obj.__unit then
          if field == 'ObjectType' then return obj.ot end
          if field == '<WorldMapId>k__BackingField' then return obj.id end
          if field == '<BornPos>k__BackingField' then return obj.pos end
          if field == 'm_CreateDataCache' then return obj.cdc end
          if field == '<SpawnerId>k__BackingField' then return obj.spawner end
          if field == 'm_DestroyCD' then return 0 end
          return nil
        end
        if field == 'x' or field == 'y' or field == 'z' then return obj[field] end
      end
      return nil
    end
    G.set = function() return true end
    G.invoke = function(obj, method, args)
      if obj == UNITS then
        if not env.has_mgr then return nil end
        if method == 'get_Values' then
          if env.throw_in == 'get_Values' then error('模拟反射异常') end
          return vals_for(env.units)
        end
        return nil
      end
      if type(obj) == 'table' and obj[method] then
        return obj[method](upack(args or {}))
      end
      return nil
    end

    local ctx = { game = G }
    ctx.log = function(m) env.log[#env.log + 1] = tostring(m) end
    ctx.setting = function(key, def)
      if key == 'egg_radar' then return env.egg_radar end
      if key == 'radar_max_m' then return 600 end
      if key == 'scan_once' then return 0 end
      if key == 'aoi_pct' then return 100 end
      return def
    end
    ctx.write_state = function(name, text)
      env.writes[#env.writes + 1] = { name = name, text = text }
      return true
    end
    ctx.report = function() return true end
    ctx.key_down = function() return false end
    ctx.world_ready = function() return true end
    env.ctx = ctx
    env.mod = chunk()
    return env
  end

  -- 取最后一次写入某个文件的内容
  local function last_write(env, name)
    local out = nil
    for _, w in ipairs(env.writes) do
      if w.name == name then out = w.text end
    end
    return out
  end

  local function opened_has(env, key)
    local t = last_write(env, 'chests-opened.txt')
    if not t then return false end
    for line in t:gmatch('[^\n]+') do
      if line:find(key, 1, true) then return true end
    end
    return false
  end

  -- 取最后一次 snapshot.txt 里的 state=（valid / partial / invalid）
  local function snapshot_state(env)
    local t = last_write(env, 'snapshot.txt')
    if not t then return 'none' end
    for line in t:gmatch('[^\n]+') do
      local st = line:match('^state=(.+)$')
      if st then return (st:gsub('%s+$', '')) end
    end
    return 'none'
  end

  local KEY = '110.0,100.0'

  local out = {}

  -- A：先看到箱子，再把 WorldMapMgr 拿掉（模拟切图/加载），
  --    旧实现会把空单位表当成「箱子都不见了」，玩家 0m → 误记已开启。
  do
    local env = build()
    env.units = { chest_unit(10000999, 110, 100) }
    env.mod.on_start(env.ctx)
    env.mod.on_tick(env.ctx, 1.1)
    local seen_before = last_write(env, 'chests.txt')
    env.has_mgr = false
    env.units = {}
    env.mod.on_tick(env.ctx, 1.1)
    env.mod.on_tick(env.ctx, 1.1)
    out.A = {
      saw_chest_first = seen_before ~= nil and seen_before:find('10000999', 1, true) ~= nil,
      opened = opened_has(env, KEY),
      log = env.log,
    }
  end

  -- B：先看到箱子，然后关掉蛋雷达（箱子仍在单位表里）。
  --    旧实现会跳过整个采集，chests_now 为空 → 误记已开启。
  do
    local env = build()
    env.units = { chest_unit(10000999, 110, 100) }
    env.mod.on_start(env.ctx)
    env.mod.on_tick(env.ctx, 1.1)
    env.egg_radar = false
    env.mod.on_tick(env.ctx, 1.1)
    env.mod.on_tick(env.ctx, 1.1)
    local chests_text = last_write(env, 'chests.txt')
    out.B = {
      opened = opened_has(env, KEY),
      chests_kept = chests_text ~= nil and chests_text:find('10000999', 1, true) ~= nil,
      radar_has_line = #env.writes > 0,
      log = env.log,
    }
  end

  -- C：对照。箱子真的从单位表消失（枚举正常）→ 应该写已开启。
  -- 判定要求「连续 missNeed（默认 3）轮都看不到」，所以这里要 tick 够次数。
  do
    local env = build()
    env.units = { chest_unit(10000999, 110, 100) }
    env.mod.on_start(env.ctx)
    env.mod.on_tick(env.ctx, 1.1)
    env.units = {}
    env.mod.on_tick(env.ctx, 1.1)
    env.mod.on_tick(env.ctx, 1.1)
    env.mod.on_tick(env.ctx, 1.1)
    out.C = {
      opened = opened_has(env, KEY),
      log = env.log,
    }
  end

  -- D：先成功一轮，再让 get_Values 抛异常。
  --    旧实现只在外层 pcall 捕获，snap.valid 保留上一轮的 true，
  --    write_snapshot 仍会写 state=valid —— 这就是第 4 轮报告的 P1-A。
  do
    local env = build()
    env.units = { chest_unit(10000999, 110, 100) }
    env.mod.on_start(env.ctx)
    env.mod.on_tick(env.ctx, 1.1)
    local before = last_write(env, 'snapshot.txt')
    env.throw_in = 'get_Values'
    env.mod.on_tick(env.ctx, 1.1)
    env.mod.on_tick(env.ctx, 1.1)
    local after = last_write(env, 'snapshot.txt')
    out.D = {
      was_valid = before ~= nil and before:find('state=valid', 1, true) ~= nil,
      now_state = snapshot_state(env),
      opened = opened_has(env, KEY),
      log = env.log,
    }
  end

  -- E：枚举撞上 SCAN_UNIT_MAX（20000）被截断 → 必须是 partial，不能是 valid。
  do
    local env = build()
    local many = {}
    for i = 1, 20001 do
      many[i] = { __unit = true, ot = 12, id = 50000000 + i, pos = { x = 110, y = 0, z = 100 } }
    end
    env.units = many
    env.mod.on_start(env.ctx)
    env.mod.on_tick(env.ctx, 1.1)
    out.E = {
      now_state = snapshot_state(env),
      egg_written = last_write(env, 'eggs.txt'),
      log = env.log,
    }
  end

  -- F：关掉蛋雷达，蛋仍在视野里 → eggs.txt 必须继续更新（P1-B 的修法）。
  --    否则文件停在旧内容，GUI 会拿它当「这些蛋现在都不在」的证据。
  do
    local env = build()
    env.units = {
      { __unit = true, ot = 3, id = 7000001, pos = { x = 112, y = 0, z = 100 } },
      { __unit = true, ot = 31, id = 7000002, pos = { x = 112, y = 0, z = 100 },
        spawner = 50018, cd = 0 },
    }
    env.egg_radar = false
    env.mod.on_start(env.ctx)
    env.mod.on_tick(env.ctx, 1.1)
    env.mod.on_tick(env.ctx, 1.1)
    local eggs_text = last_write(env, 'eggs.txt')
    out.F = {
      eggs_written = eggs_text ~= nil,
      eggs_has_id = eggs_text ~= nil and eggs_text:find('7000002', 1, true) ~= nil,
      eggs_valid_mark = eggs_text ~= nil and eggs_text:find('#snapshot=valid', 1, true) ~= nil,
      log = env.log,
    }
  end

  -- G：SpawnerId 是「巢」的值，但旁边有可交互外壳 → 这是真蛋，不能当空窝排除。
  --    2026-12-09 实测地图 101 的蛋 300031 就是这种情况（有外壳、可拾取、spawner=550001），
  --    旧实现只看 spawner 就把它过滤掉了（日志 `spawner排除=1 无外壳=0`）。
  do
    local env = build()
    env.units = {
      { __unit = true, ot = 3, id = 7000011, pos = { x = 112.2, y = 0, z = 100.1 } },
      { __unit = true, ot = 31, id = 7000012, pos = { x = 112, y = 0, z = 100 },
        spawner = 550001, cd = 0 },
    }
    env.mod.on_start(env.ctx)
    env.mod.on_tick(env.ctx, 1.1)
    env.mod.on_tick(env.ctx, 1.1)
    local eggs_text = last_write(env, 'eggs.txt')
    out.G = {
      eggs_has_id = eggs_text ~= nil and eggs_text:find('7000012', 1, true) ~= nil,
      log = env.log,
    }
  end

  -- H：SpawnerId 是「巢」的值**且**没有任何外壳 → 才算空窝，应被排除。
  do
    local env = build()
    env.units = {
      { __unit = true, ot = 3, id = 7000021, pos = { x = 400, y = 0, z = 400 } },
      { __unit = true, ot = 31, id = 7000022, pos = { x = 112, y = 0, z = 100 },
        spawner = 550001, cd = 0 },
    }
    env.mod.on_start(env.ctx)
    env.mod.on_tick(env.ctx, 1.1)
    env.mod.on_tick(env.ctx, 1.1)
    local eggs_text = last_write(env, 'eggs.txt')
    out.H = {
      eggs_has_id = eggs_text ~= nil and eggs_text:find('7000022', 1, true) ~= nil,
      log = env.log,
    }
  end

  return out
end
