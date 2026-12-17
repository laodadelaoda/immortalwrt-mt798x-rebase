local http = require "luci.http"
local sys = require "luci.sys"
local fs = require "nixio.fs"
local jsonc = require "luci.jsonc"
require "map_helper"
local dispatcher = require "luci.dispatcher"
local translate = require("luci.i18n").translate

module("luci.controller.easymesh_n60", package.seeall)

local function read_config_value(path, key)
	local data = fs.readfile(path)
	if not data then
		return nil
	end

	for line in data:gmatch("[^\r\n]+") do
		local value = line:match("^" .. key .. "=(.*)$")
		if value ~= nil then
			return value
		end
	end

	return nil
end

local function process_running(name)
	return sys.call("pidof " .. name .. " >/dev/null 2>&1") == 0
end

local function role_name(role)
	if role == "01" then
		return translate("Controller")
	elseif role == "02" then
		return translate("Agent")
	end
	return translate("Unknown")
end

local function load_topology()
	local result = {}
	if not process_running("mapd") or not fs.access("/tmp/mapd_ctrl") then
		return result
	end

	fs.unlink("/tmp/dump.txt")
	local ok, response = pcall(c_get_runtime_topology)
	if not ok or type(response) ~= "table" or response.status ~= "SUCCESS" or
		type(response.luaTopologyInfo) ~= "string" then
		return result
	end

	local parsed = jsonc.parse(response.luaTopologyInfo)
	if type(parsed) ~= "table" or type(parsed["topology information"]) ~= "table" then
		return result
	end

	local own_iface = read_config_value("/etc/map/1905d.cfg", "al_inf")
	local own_mac
	if own_iface and own_iface:match("^[%w_.:%-]+$") then
		own_mac = fs.readfile("/sys/class/net/" .. own_iface .. "/address")
		if own_mac then
			own_mac = own_mac:lower():gsub("%s+", "")
		end
	end

	for _, device in ipairs(parsed["topology information"]) do
		if type(device) == "table" then
			local mac = tostring(device["AL MAC"] or "")
			local role = tostring(device["Device role"] or ""):upper()
			local upstream = tostring(device["Upstream 1905 device"] or "")
			local is_local = own_mac ~= nil and mac:lower() == own_mac

			result[#result + 1] = {
				mac = mac,
				role = role_name(role),
				role_code = role,
				map_version = tostring(device["MAP Version"] or "-"),
				distance = tostring(device["Distance from controller"] or "-"),
				upstream = upstream ~= "" and upstream or "-",
				is_local = is_local
			}
		end
	end

	return result
end

function index()
	if not fs.access("/etc/init.d/easymesh") then
		return
	end

	entry({"admin", "mtk"}, firstchild(), _("MTK"), 90)
	local page = entry({"admin", "mtk", "multi_ap"},
		call("action_status"), _("EasyMesh"), 5)
	page.dependent = false

	entry({"admin", "mtk", "multi_ap", "service"},
		post("action_service")).leaf = true
	entry({"admin", "mtk", "multi_ap", "onboard"},
		post("action_onboard")).leaf = true
end

function action_status()
	local role_config = read_config_value("/etc/map/mapd_cfg", "DeviceRole") or "0"
	local al_iface = read_config_value("/etc/map/1905d.cfg", "al_inf") or "-"
	local topology = load_topology()
	local runtime_role = translate("Not available")

	for _, device in ipairs(topology) do
		if device.is_local then
			runtime_role = device.role
			break
		end
	end

	luci.template.render("easymesh_n60/status", {
		service_enabled = fs.access("/etc/rc.d/S99easymesh"),
		wapp_running = process_running("wapp"),
		p1905_running = process_running("p1905_managerd"),
		mapd_running = process_running("mapd"),
		role_config = role_config,
		runtime_role = runtime_role,
		al_iface = al_iface,
		topology = topology,
		topology_available = #topology > 0
	})
end

function action_service()
	local action = http.formvalue("action")

	if action == "enable" then
		sys.call("/etc/init.d/easymesh enable >/dev/null 2>&1")
		sys.call("/etc/init.d/easymesh start >/dev/null 2>&1")
	elseif action == "disable" then
		sys.call("/etc/init.d/easymesh stop >/dev/null 2>&1")
		sys.call("/etc/init.d/easymesh disable >/dev/null 2>&1")
	end

	http.redirect(dispatcher.build_url("admin", "mtk", "multi_ap"))
end

function action_onboard()
	if fs.access("/tmp/mapd_ctrl") and process_running("mapd") then
		local ok, response = pcall(c_trigger_multi_ap_on_boarding, "1")
		if ok and type(response) == "table" and response.status == "SUCCESS" then
			fs.writefile("/tmp/easymesh-n60-pairing", tostring(os.time() + 120) .. "\n")
		end
	end

	http.redirect(dispatcher.build_url("admin", "mtk", "multi_ap"))
end
