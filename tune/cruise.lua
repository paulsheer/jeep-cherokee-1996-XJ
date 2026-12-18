-- Jeep XJ 4.0L cruise control (rusEFI Lua)
-- Vacuum servo: vacuum solenoid on luaOutputPins1 (B10), vent solenoid on
-- luaOutputPins2 (B11), servo power relay on luaOutputPins3 (B12).
-- EVAP purge: luaOutputPins4 (B13 Coil 5 = IGN5).
-- Buttons: resistor ladder on C3 (auxAnalogInputs1 = "C3 AUX2").
-- Brake cancel: D5 (brakePedalPin), read via brakePedalState.

-- PWM channels (0-based index into luaOutputPins1..4)
local CH_VACUUM = 0
local CH_VENT   = 1
local CH_RELAY  = 2
local CH_PURGE  = 3        -- luaOutputPins4 = B13 Coil 5 (IGN5, EVAP purge)
local PWM_FREQ  = 200      -- Hz; solenoids are on/off, duty sets the rate

-- Speed limits (km/h; getSensor("VehicleSpeed") returns km/h)
local MIN_ENGAGE_KMH = 40
local RESUME_MIN_KMH  = 30
local MAX_KMH         = 170

-- Button ladder thresholds (V at the V33 node). Verify at first key-on:
-- no button should read ~4.0 V, not 5.0 V (see 01_CRUISE_CONTROL_WIRING.md 3.3).
local TH_ONOFF_SET   = 2.26   -- ON/OFF <-> SET/COAST midpoint
local TH_SET_RESUME  = 3.40   -- SET/COAST <-> RESUME/ACCEL midpoint
local TH_RESUME_NONE = 3.83   -- RESUME/ACCEL <-> none midpoint

-- PID (output clamped to [-100, +100] = +/-100% effort)
local PID_KP = 10.0
local PID_KI = 0.5
local PID_KD = 2.0
local DEADBAND = 3          -- |output| below this holds the servo (no chatter)

-- Coast/accel behaviour
local STEP_KMH   = 1.0      -- one step per tap
local RATE_KMH_S = 2.0      -- continuous rate while a button is held

-- Debounce (ticks of a stable reading)
local DEBOUNCE = 5

-- Idle bump under power-steering load (C100-A12 -> C9 BUTTON3)
local PS_CH         = 0      -- getAuxDigital index for luaDigitalInputPins1 = "C9 BUTTON3"
-- BUTTON3 is pull-down (active at +12 V). The stock PS pressure switch is
-- switch-to-ground, so wire a pull-up (1 kOhm) from C9 to +12 V: switch OPEN
-- (no load) reads true, switch CLOSED (load) reads false.
local PS_LOAD_STATE = false  -- input value that means "under load"
local PS_IDLE_ADD   = 20.0   -- percent_t adder to the running idle position
local PS_DEBOUNCE   = 3      -- ticks of a stable reading before switching

local psCandidate = PS_LOAD_STATE
local psCount     = 0
local psStable    = false    -- true = under load, bump applied

local function applyIdleBump(load)
    setIdleAdd(load and PS_IDLE_ADD or 0)
end

-- EVAP canister purge (factory-faithful: duty ~ load, gated by closed loop).
-- lambdaCurrentlyGood is the compensation gate: with STFT enabled the wideband
-- trims purge vapor back to the lambda table. The '96 has no canister-load
-- sensor, so duty caps well below 100%.
local PURGE_FREQ      = 10     -- Hz; Chrysler duty-cycle purge ~10 Hz
local PURGE_MIN_CLT   = 70.0   -- degC: purge only when fully warm
local PURGE_MIN_RPM   = 1400   -- off-idle: no purge at idle
local PURGE_MIN_MAP   = 35.0   -- kPa: below this, airflow can't dilute vapor
local PURGE_MAX_MAP   = 85.0   -- kPa: WOT cutoff (1-bar MAP)
local PURGE_MIN_DUTY  = 0.15   -- duty at the low-load edge of the window
local PURGE_MAX_DUTY  = 0.60   -- max duty at high load

local function computePurgeDuty(clt, rpm, map, dfco, lambdaGood)
    if clt == nil or rpm == nil or map == nil then return 0 end
    if dfco == nil or lambdaGood == nil then return 0 end
    if clt < PURGE_MIN_CLT then return 0 end
    if lambdaGood <= 0 then return 0 end
    if dfco > 0 then return 0 end
    if rpm < PURGE_MIN_RPM then return 0 end
    if map < PURGE_MIN_MAP or map > PURGE_MAX_MAP then return 0 end
    local f = (map - PURGE_MIN_MAP) / (PURGE_MAX_MAP - PURGE_MIN_MAP)
    return PURGE_MIN_DUTY + (PURGE_MAX_DUTY - PURGE_MIN_DUTY) * f
end

-- Button states
local BTN_NONE     = 0
local BTN_ONOFF    = 1
local BTN_SETCOAST = 2
local BTN_RESACCEL = 3

local pid = Pid.new(PID_KP, PID_KI, PID_KD, -100, 100)

local engaged    = false
local targetKmh  = 0
local lastKmh    = 0
local coasting   = false   -- SET/COAST held
local acceling   = false   -- RESUME/ACCEL held

local btnCandidate = BTN_NONE
local btnCount     = 0
local btnStable    = BTN_NONE
local btnPrev      = BTN_NONE

local tickTimer = Timer.new()

local function readButton()
    local v = getAuxAnalog(0)
    if v == nil then return BTN_NONE end
    if v < TH_ONOFF_SET   then return BTN_ONOFF    end
    if v < TH_SET_RESUME  then return BTN_SETCOAST end
    if v < TH_RESUME_NONE then return BTN_RESACCEL end
    return BTN_NONE
end

local function setServo(vacuumDuty, ventDuty)
    setPwmDuty(CH_VACUUM, vacuumDuty)
    setPwmDuty(CH_VENT,   ventDuty)
end

local function disengage(reason)
    engaged  = false
    coasting = false
    acceling = false
    pid:reset()
    setServo(0, 0)
    setPwmDuty(CH_RELAY, 0)
    if reason ~= nil then
        print("Cruise OFF: " .. reason)
    end
end

local function engage(newTarget)
    targetKmh = newTarget
    lastKmh   = newTarget
    engaged   = true
    pid:reset()
    setPwmDuty(CH_RELAY, 1)
    print("Cruise ON target=" .. math.floor(newTarget) .. " km/h")
end

-- Initialize outputs off (failsafe: relay de-energized = servo unpowered)
startPwm(CH_VACUUM, PWM_FREQ, 0)
startPwm(CH_VENT,   PWM_FREQ, 0)
startPwm(CH_RELAY,  PWM_FREQ, 0)
startPwm(CH_PURGE,  PURGE_FREQ, 0)

function onTick()
    local dt = tickTimer:getElapsedSeconds()
    tickTimer:reset()

    local speed = getSensor("VehicleSpeed")
    if speed == nil then speed = 0 end

    -- Debounce the button ladder
    local raw = readButton()
    if raw == btnCandidate then
        btnCount = btnCount + 1
        if btnCount >= DEBOUNCE then btnStable = btnCandidate end
    else
        btnCandidate = raw
        btnCount     = 1
    end

    -- Rising edge: none -> button
    if btnStable ~= BTN_NONE and btnPrev == BTN_NONE then
        if btnStable == BTN_ONOFF then
            if engaged then disengage("on/off") end
        elseif btnStable == BTN_SETCOAST then
            if not engaged then
                if speed >= MIN_ENGAGE_KMH then engage(speed) end
            else
                targetKmh = math.max(MIN_ENGAGE_KMH, targetKmh - STEP_KMH)
                coasting  = true
            end
        elseif btnStable == BTN_RESACCEL then
            if not engaged then
                if lastKmh >= RESUME_MIN_KMH and speed >= RESUME_MIN_KMH then
                    engage(lastKmh)
                end
            else
                targetKmh = math.min(MAX_KMH, targetKmh + STEP_KMH)
                acceling  = true
            end
        end
    end

    -- Continuous coast/accel while held
    if coasting and btnStable == BTN_SETCOAST then
        targetKmh = math.max(MIN_ENGAGE_KMH, targetKmh - RATE_KMH_S * dt)
    end
    if acceling and btnStable == BTN_RESACCEL then
        targetKmh = math.min(MAX_KMH, targetKmh + RATE_KMH_S * dt)
    end
    if btnStable == BTN_NONE then
        coasting = false
        acceling = false
    end
    btnPrev = btnStable

    -- Idle bump under power-steering load (independent of cruise)
    local psRaw  = getAuxDigital(PS_CH)
    local psLoad = (psRaw ~= nil) and (psRaw == PS_LOAD_STATE)
    if psLoad == psCandidate then
        psCount = psCount + 1
        if psCount >= PS_DEBOUNCE and psLoad ~= psStable then
            psStable = psLoad
            applyIdleBump(psStable)
            print("Idle bump " .. (psStable and "ON" or "OFF"))
        end
    else
        psCandidate = psLoad
        psCount     = 1
    end

    -- Safety: brake cancels (hardware path also cuts servo power via V30)
    local brake = getOutput("brakePedalState")
    if engaged and brake ~= nil and brake > 0 then
        disengage("brake")
    end

    -- Safety: speed out of range cancels
    if engaged and (speed < MIN_ENGAGE_KMH or speed > MAX_KMH) then
        disengage("speed")
    end

    -- PID: split output between vacuum (+) and vent (-)
    if engaged then
        local out = pid:get(targetKmh, speed)
        if math.abs(out) < DEADBAND then
            setServo(0, 0)                        -- hold position
        elseif out > 0 then
            setServo(math.min(1.0, out / 100.0), 0)   -- pull throttle
        else
            setServo(0, math.min(1.0, -out / 100.0))  -- release throttle
        end
    end

    -- EVAP canister purge (independent of cruise)
    setPwmDuty(CH_PURGE, computePurgeDuty(
        getSensor("CLT"), getSensor("RPM"), getSensor("MAP"),
        getOutput("dfcoActive"), getOutput("lambdaCurrentlyGood")))
end
