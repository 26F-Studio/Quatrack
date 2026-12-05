if love._os=='Web' then
    -- love.js runs Lua 5.1: a missing file must read as nil, and math.log has no base argument
    local oldRead=love.filesystem.read
    love.filesystem[('read')]=function(a,b,...)
        local path=(a=='string' or a=='data') and b or a
        if love.filesystem.getInfo(path) then return oldRead(a,b,...) end
    end
    if math.log(8,2)~=3 then
        local log=math.log
        math[('log')]=function(x,base)
            return base and log(x)/log(base) or log(x)
        end
    end
end

function love.conf(t)
    local identity='Quatrack'
    local mobile=love._os=='Android' or love._os=='iOS'
    local msaa=4
    local portrait=false

    local fs=love.filesystem
    fs.setIdentity(identity)
    do -- Load grapgic settings from conf/settings
        local fileData=fs.read('conf/settings')
        if fileData then
            msaa=tonumber(fileData:match('"msaa":(%d+)')) or 0
            portrait=mobile and fileData:find('"portrait":true') and true
        end
    end

    t.identity=identity--Saving folder
    t.version="11.4"
    t.gammacorrect=false
    t.appendidentity=true-- Search files in source then in save directory
    t.accelerometerjoystick=false-- Accelerometer=joystick on ios/android
    if t.audio then
        t.audio.mic=false
        t.audio.mixwithsystem=true
    end

    local M=t.modules
    M.window,M.system,M.event,M.thread=true,true,true,true
    M.timer,M.math,M.data=true,true,true
    M.video,M.audio,M.sound=true,true,true
    M.graphics,M.font,M.image=true,true,true
    M.mouse,M.touch,M.keyboard,M.joystick=true,true,true,true
    M.physics=false

    local W=t.window
    W.vsync=0-- Unlimited FPS
    W.msaa=msaa-- Multi-sampled antialiasing
    W.depth=0-- Bits/samp of depth buffer
    W.stencil=1-- Bits/samp of stencil buffer
    W.display=1-- Monitor ID
    W.highdpi=true-- High-dpi mode for the window on a Retina display
    W.x,W.y=nil,nil
    W.borderless=mobile
    W.resizable=not mobile
    W.fullscreentype=mobile and "exclusive" or "desktop" -- Fullscreen type
    if portrait then
        W.width,W.height=720,1280
        W.minwidth,W.minheight=360,640
    else
        W.width,W.height=1280,720
        W.minwidth,W.minheight=640,360
    end
    W.title="Quatrack "..require"version".string

    if fs.getInfo('assets/image/icon.png') then
        W.icon='assets/image/icon.png'
    end
end
