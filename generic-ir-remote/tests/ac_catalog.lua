package.path = "src/?.lua;" .. package.path
local catalog = require "ac.protocol_catalog"
local registry = require "ac.registry"
local state = require "ac.state"
local zosung = require "ir.zosung"
for id, encoder in pairs(catalog.encoders) do registry.register(id, encoder) end
local models, count = 0, 0
for _, entry in ipairs(catalog.index) do
  local id = "irac-" .. entry.protocol:lower():gsub("_", "-")
  assert(not registry.encode(id, state.initial(), {}, 999))
  for _, model in ipairs(entry.models) do
    models = models + 1
    local features = registry.describe(id, model.value)
    assert(type(features.fan_modes) == "table" and #features.fan_modes > 0,
      id .. "/" .. model.value .. ": missing fan modes")
    local supported = {}
    for _, fan in ipairs(features.fan_modes) do supported[fan] = true end
    for _, mode in ipairs(features.modes) do
      for _, fan in ipairs(features.fan_modes) do
        for _, power in ipairs({true, false}) do
          local current = state.initial()
          local desired, frames = registry.encode(id, current, {
            power = power, mode = mode, fan = fan,
            temperature = math.max(features.min_temperature, math.min(24, features.max_temperature)),
            swing_vertical = model.vertical and "auto" or "off",
            swing_horizontal = model.horizontal and "auto" or "off"
          }, model.value, current)
          assert(desired, id .. "/" .. model.value .. ": " .. tostring(frames))
          if #frames > 0 then assert(registry.to_payload(frames)) end
          count = count + 1
        end
      end
    end
    for _, fan in ipairs({"auto", "low", "medium", "high"}) do
      if not supported[fan] then
        local current = state.initial()
        local desired, err = registry.encode(id, current, {
          power = true, mode = features.modes[1], fan = fan,
          temperature = math.max(features.min_temperature, math.min(24, features.max_temperature))
        }, model.value, current)
        assert(not desired and tostring(err):match("Fan mode is not supported"),
          id .. "/" .. model.value .. ": unsupported fan was accepted: " .. fan)
      end
    end
  end
end
-- LG6711A20083V preserves four distinct common fan choices in the pinned
-- upstream implementation even though its native LG fan codes differ by model.
local lg = registry.describe("irac-lg", 5)
assert(table.concat(lg.fan_modes, ",") == "auto,low,medium,high")
-- Hitachi AC296 has no swing setters upstream. An uninitialized fan bit once
-- made captures look swing-dependent; the scrubbed capture must not offer swing.
local hitachi296 = registry.describe("irac-hitachi-ac296", 0)
assert(table.concat(hitachi296.swing_modes, ",") == "off")
-- Open-PR encoders are flagged experimental; pinned upstream encoders are not.
local experimental = {}
for _, entry in ipairs(catalog.index) do
  for _, model in ipairs(entry.models) do
    if model.experimental then experimental[#experimental + 1] = entry.protocol .. "/" .. model.value end
  end
end
table.sort(experimental)
assert(table.concat(experimental, ",") == "BLUESTAR/0,DAIKIN200/0,GREE/4," ..
  "IREXT_DAEWOO/11272,IREXT_DAEWOO/2807,IREXT_DAEWOO/3022,IREXT_DAEWOO/3327," ..
  "IREXT_SAMSUNG/10007,IREXT_SAMSUNG/11842,IREXT_SAMSUNG/25096,IREXT_SAMSUNG/2807," ..
  "IREXT_SAMSUNG/3237,IREXT_SAMSUNG/7202,ISLANDAIRE_AC/0",
  "unexpected experimental set: " .. table.concat(experimental, ","))
-- IRext remotes advertise only modes whose frames exist for every listed fan
-- and setpoint, and model numbers are IRext remote numbers.
local samsung = registry.describe("irac-irext-samsung", 10007)
assert(table.concat(samsung.modes, ",") == "cool,heat")
assert(table.concat(samsung.swing_modes, ",") == "off")
local cool = { power = true, mode = "cool", temperature = 24, fan = "auto",
  swing_vertical = "off", swing_horizontal = "off" }
local from_off = select(2, registry.encode("irac-irext-samsung", state.initial(), cool, 25096,
  { power = false, swing_vertical = "off", swing_horizontal = "off" }))
assert(type(from_off) == "table" and #from_off == 1 and from_off[1].carrier_hz == 38000)
assert(not registry.encode("irac-irext-samsung", state.initial(), { mode = "auto", power = true }, 10007))
-- Long idle continuations are accepted only after a full uint16 idle.
assert(zosung.encode_timings({500,65535,0,40000}))
assert(not pcall(zosung.encode_timings,{0,500}))
assert(not pcall(zosung.encode_timings,{500,100,0,100}))
print("AC catalog registry/payload checks passed: " .. models .. " models, " .. count .. " commands")
