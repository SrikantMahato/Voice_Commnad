"""
Billa - Multilingual Smart Home Voice Assistant (Hindi, English & Bhojpuri)
Controls Atomberg Smart Fan (Cloud API), Android TV (Direct Wi-Fi ADB),
and AC / IR Appliances (Broadlink IR Blaster + Home Assistant + Webhooks).
Mobile-first auth: Create Account first -> Login with Mobile Number.
"""
from __future__ import annotations

import os
import sys
from functools import wraps

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

from flask import Flask, jsonify, redirect, render_template, request, send_from_directory, session, url_for

from android_tv_client import AndroidTVError, scan_lan_android_tvs
from atomberg_client import AtombergError
from cert_utils import ensure_https_cert, get_lan_ipv4_addresses
from home_bridges import FanBridgeError, LightBridgeError, PlugBridgeError, SmartHomeHub
from intent_parser import build_reply, has_explicit_hindi_marker, match_tv_channel, parse_best_intent
from ir_ac_client import BroadlinkError
import assistant_brain


STATIC_DIR = os.path.join(CURRENT_DIR, "static")
app = Flask(
    __name__,
    template_folder=os.path.join(CURRENT_DIR, "templates"),
    static_folder=STATIC_DIR,
)
hub = SmartHomeHub()
app.secret_key = hub.get_session_secret()
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"


def _current_user():
    user = session.get("billa_user")
    if isinstance(user, dict) and user.get("mobile"):
        # Verify user still exists in registered accounts
        if hub.find_user(user["mobile"]):
            return user
        session.pop("billa_user", None)
    return None


def _json_dict() -> dict:
    raw = request.get_json(silent=True)
    return raw if isinstance(raw, dict) else {}


def _is_authenticated() -> bool:
    return _current_user() is not None


def require_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not _is_authenticated():
            return jsonify({"ok": False, "auth_required": True, "error": "Please login with your mobile number"}), 401
        return fn(*args, **kwargs)
    return wrapper


@app.route("/")
def index():
    if not _is_authenticated():
        return redirect(url_for("login_page"))
    return render_template("index.html")


@app.route("/login")
def login_page():
    if _is_authenticated():
        return redirect(url_for("index"))
    return render_template("login.html", has_accounts=hub.has_accounts())


@app.route("/manifest.json")
def pwa_manifest():
    return send_from_directory(STATIC_DIR, "manifest.json", mimetype="application/manifest+json")


@app.route("/sw.js")
def pwa_sw():
    return send_from_directory(STATIC_DIR, "sw.js", mimetype="application/javascript")


@app.route("/api/auth/status", methods=["GET"])
def api_auth_status():
    user = _current_user()
    return jsonify({
        "ok": True,
        "authenticated": user is not None,
        "has_accounts": hub.has_accounts(),
        "user": user,
    })


@app.route("/api/auth/register", methods=["POST"])
def api_auth_register():
    data = _json_dict()
    mobile = str(data.get("mobile") or "")
    name = str(data.get("name") or "")
    ok, msg, user = hub.register_user(mobile=mobile, name=name)
    if not ok:
        status = 409 if "pehle se registered" in msg else 400
        return jsonify({"ok": False, "error": msg}), status
    # Do not auto-login: user explicitly logs in after creating account
    return jsonify({
        "ok": True,
        "message": msg,
        "user": user,
        "has_accounts": hub.has_accounts(),
    }), 201


@app.route("/api/auth/login", methods=["POST"])
def api_auth_login():
    data = _json_dict()
    mobile = str(data.get("mobile") or "")
    ok, msg, user = hub.authenticate_mobile(mobile)
    if not ok:
        status = 404 if "account nahi mila" in msg else 400
        return jsonify({"ok": False, "error": msg, "needs_register": status == 404}), status
    session["billa_user"] = user
    session.permanent = True
    return jsonify({"ok": True, "authenticated": True, "message": msg, "user": user})


@app.route("/api/auth/logout", methods=["POST"])
def api_auth_logout():
    session.pop("billa_user", None)
    return jsonify({"ok": True, "authenticated": False})


@app.route("/api/state", methods=["GET"])
def api_state():
    user = _current_user()
    if not user:
        return jsonify({
            "ok": True,
            "authenticated": False,
            "has_accounts": hub.has_accounts(),
        })
    return jsonify({
        "ok": True,
        "authenticated": True,
        "user": user,
        "state": hub.state,
        "config": hub.get_public_config(),
        "delayed_tasks": hub.scheduler.list_delayed_tasks(),
    })


@app.route("/api/mobile/info", methods=["GET"])
@require_auth
def api_mobile_info():
    port = int(os.environ.get("BILLA_PORT", "5055"))
    ssl_on = os.environ.get("BILLA_SSL", "1") != "0"
    scheme = "https" if ssl_on else "http"
    ips = get_lan_ipv4_addresses()
    urls = [f"{scheme}://{ip}:{port}" for ip in ips]
    return jsonify({
        "ok": True,
        "scheme": scheme,
        "port": port,
        "lan_ips": ips,
        "lan_urls": urls,
        "ssl_enabled": ssl_on,
    })


@app.route("/api/command", methods=["POST"])
@require_auth
def api_command():
    data = _json_dict()
    text = str(data.get("text") or "").strip()
    alternatives = data.get("alternatives")
    candidates = [str(x).strip() for x in alternatives if str(x).strip()] if isinstance(alternatives, list) else []
    if text and text not in candidates:
        candidates.insert(0, text)
    if not candidates:
        return jsonify({"ok": False, "error": "Empty command text"}), 400

    reply_lang = str(data.get("reply_lang") or hub.config.get("reply_lang") or "auto")
    last_device = str(session.get("last_device") or "")
    intent = parse_best_intent(candidates, forced_lang=reply_lang, last_device=last_device)
    if (
        (intent.get("device") == "assistant" and intent.get("action") == "unknown")
        or (intent.get("device") == "tv" and intent.get("action") == "on")
        or (intent.get("device") == "tv" and intent.get("action") == "set_channel" and intent.get("params", {}).get("channel_name"))
        or (intent.get("device") == "room" and intent.get("action") == "select")
        or intent.get("_bare_fallback")
    ):
        custom_ch = match_tv_channel(candidates[0], custom_channels=hub.config.get("tv_channels"))
        if custom_ch:
            ch_label, ch_num = custom_ch
            intent["device"] = "tv"
            intent["action"] = "set_channel"
            intent["params"] = {"channel": ch_num, "channel_name": ch_label}
            intent.pop("_bare_fallback", None)
        elif intent.get("action") in ("unknown", "select") or intent.get("_bare_fallback"):
            custom_sc = hub.find_custom_scene_in_text(candidates[0])
            if custom_sc:
                intent["device"] = "scene"
                intent["action"] = custom_sc["id"]
                intent["params"] = {"custom_name": custom_sc.get("name", custom_sc["id"])}
                intent.pop("_bare_fallback", None)
    if reply_lang == "auto":
        if intent.get("device") == "assistant" and intent.get("action") == "wake" and session.get("last_lang"):
            intent["language"] = session["last_lang"]
        else:
            # Keep sticky Bhojpuri when Chrome STT transcribes neutral nouns/commands without explicit Hindi verbs
            if (
                session.get("last_lang") == "bhojpuri"
                and intent.get("language") == "hindi"
                and not any(has_explicit_hindi_marker(c) for c in candidates)
            ):
                intent["language"] = "bhojpuri"
            if intent.get("action") != "wake":
                session["last_lang"] = intent.get("language")
    if intent.get("device") in ("fan", "light", "ac", "tv", "plug"):
        session["last_device"] = intent.get("device")

    dev = intent.get("device")
    act = intent.get("action")
    params = intent.get("params") or {}
    execution: dict = {"ok": True}

    if dev == "assistant" and act == "set_language":
        target_rl = str(params.get("reply_lang") or "auto")
        if target_rl not in ("auto", "bhojpuri", "hindi", "english"):
            target_rl = "auto"
        hub.update_preferences({"reply_lang": target_rl})
        if target_rl != "auto":
            session["last_lang"] = target_rl
        execution = {"ok": True, "reply_lang": target_rl}
    elif dev == "timer" and act == "cancel":
        cancelled_cnt = hub.scheduler.cancel_delayed_task()
        execution = {"ok": True, "cancelled_delayed": cancelled_cnt}
    elif dev == "delayed" and act == "schedule":
        pre_exec = None
        if params.get("ensure_on"):
            pre_exec = hub.execute_intent({
                "device": str(params.get("target_device", "plug")),
                "action": "on",
                "params": {},
                "room": str(params.get("room") or ""),
            })
        task = hub.schedule_delayed_action(
            seconds=int(params.get("seconds", 10)),
            device=str(params.get("target_device", "fan")),
            action=str(params.get("target_action", "off")),
            params=params.get("target_params") or {},
            room=str(params.get("room") or ""),
            label=str(params.get("label") or ""),
        )
        execution = {"ok": True if not pre_exec else pre_exec.get("ok", True), "delayed_task": task}
        if pre_exec and pre_exec.get("plug_error"):
            execution["plug_error"] = pre_exec["plug_error"]
    elif dev == "assistant" and act in ("weather", "joke", "shayari", "date", "math", "unknown"):
        lang = intent.get("language") or "hindi"
        if act == "weather":
            city = str(params.get("city") or hub.config.get("ai", {}).get("city") or "Patna")
            execution["brain_reply"] = assistant_brain.fetch_weather(city=city, lang=lang)
        elif act == "joke":
            execution["brain_reply"] = assistant_brain.get_random_joke(lang)
        elif act == "shayari":
            execution["brain_reply"] = assistant_brain.get_shayari(lang)
        elif act == "date":
            execution["brain_reply"] = assistant_brain.get_date_day_reply(lang)
        elif act == "math":
            m_ans = assistant_brain.try_simple_math(str(params.get("expr") or candidates[0]), lang)
            if m_ans:
                execution["brain_reply"] = m_ans
        elif act == "unknown":
            ai_cfg = hub.config.get("ai", {})
            if ai_cfg.get("api_key"):
                ai_ans = assistant_brain.ask_ai_brain(
                    candidates[0],
                    lang=lang,
                    provider=ai_cfg.get("provider", "gemini"),
                    api_key=ai_cfg.get("api_key", ""),
                )
                if ai_ans:
                    intent["action"] = "ai_query"
                    execution["brain_reply"] = ai_ans
    else:
        execution = hub.execute_intent(intent)
        if dev == "scene" and params.get("custom_name"):
            lang = intent.get("language") or "hindi"
            cname = params["custom_name"]
            if lang == "bhojpuri":
                execution["brain_reply"] = f"'{cname}' कस्टम सीन चालू कर देहनी मालिक!"
            elif lang == "hindi":
                execution["brain_reply"] = f"'{cname}' कस्टम सीन चालू कर दिया है।"
            else:
                execution["brain_reply"] = f"Custom scene '{cname}' activated."

    reply_state = execution.get("target_states") or hub.state
    reply_text, tts_lang = build_reply(intent, reply_state, extra=execution)
    hub.append_history(intent.get("raw_text") or candidates[0], reply_text, intent)

    return jsonify({
        "ok": True,
        "intent": intent,
        "execution": execution,
        "reply": reply_text,
        "tts_lang": tts_lang,
        "reply_lang": hub.config.get("reply_lang", "auto"),
        "state": hub.state,
        "delayed_tasks": hub.scheduler.list_delayed_tasks(),
    })


@app.route("/api/device/control", methods=["POST"])
@require_auth
def api_device_control():
    data = _json_dict()
    device = str(data.get("device") or "")
    action = str(data.get("action") or "")
    params = data.get("params") or {}
    room = str(data.get("room") or "")
    reply_lang = str(data.get("reply_lang") or hub.config.get("reply_lang") or "auto")

    if not device or not action:
        return jsonify({"ok": False, "error": "Missing device or action"}), 400
    if "params" in data and data.get("params") is not None and not isinstance(data.get("params"), dict):
        return jsonify({"ok": False, "error": "Invalid params (expected object)"}), 400
    params = params if isinstance(params, dict) else {}
    for int_key in ("speed", "temperature", "volume", "channel", "brightness", "timer", "hours", "delta"):
        if int_key in params:
            val = params[int_key]
            if isinstance(val, bool) or val is None:
                return jsonify({"ok": False, "error": f"Invalid numeric parameter: {int_key}"}), 400
            try:
                int(val)
            except (TypeError, ValueError):
                return jsonify({"ok": False, "error": f"Invalid numeric parameter: {int_key}"}), 400

    intent = {
        "raw_text": f"[UI] {device}:{action}",
        "command_text": f"{device} {action}",
        "wake_detected": False,
        "language": "english" if reply_lang == "auto" else reply_lang,
        "device": device,
        "action": action,
        "params": params,
        "room": room,
    }
    execution = hub.execute_intent(intent)
    reply_state = execution.get("target_states") or hub.state
    reply_text, tts_lang = build_reply(intent, reply_state, extra=execution)

    return jsonify({
        "ok": execution.get("ok", True),
        "execution": execution,
        "reply": reply_text,
        "tts_lang": tts_lang,
        "state": hub.state,
        "delayed_tasks": hub.scheduler.list_delayed_tasks(),
    })


@app.route("/api/atomberg/sync", methods=["POST"])
@require_auth
def api_atomberg_sync():
    try:
        fan = hub.sync_atomberg_state()
        return jsonify({"ok": True, "fan": fan, "state": hub.state})
    except AtombergError as exc:
        return jsonify({"ok": False, "error": exc.message, "offline": exc.offline}), exc.status_code or 400


@app.route("/api/config/atomberg", methods=["POST"])
@require_auth
def api_config_atomberg():
    data = _json_dict()
    api_key = str(data.get("api_key") or "")
    refresh_token = str(data.get("refresh_token") or "")
    device_id = str(data.get("device_id") or "")
    enabled = bool(data.get("enabled", True))
    try:
        result = hub.configure_atomberg(api_key, refresh_token, device_id=device_id, enabled=enabled)
        return jsonify({"ok": True, "result": result, "config": hub.get_public_config(), "state": hub.state})
    except AtombergError as exc:
        return jsonify({"ok": False, "error": exc.message, "offline": exc.offline}), exc.status_code or 400


@app.route("/api/tv/scan", methods=["GET"])
@require_auth
def api_tv_scan():
    devices = scan_lan_android_tvs(port=5555)
    return jsonify({"ok": True, "devices": devices})


@app.route("/api/config/android_tv", methods=["POST"])
@require_auth
def api_config_android_tv():
    data = _json_dict()
    host = str(data.get("host") or "").strip()
    try:
        port = int(data.get("port") or 5555)
        if not (1 <= port <= 65535):
            raise ValueError
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Invalid ADB port (must be 1-65535)"}), 400
    mac_address = str(data.get("mac_address") or "").strip()
    enabled = bool(data.get("enabled", True))
    try:
        result = hub.configure_android_tv(host=host, port=port, enabled=enabled, mac_address=mac_address)
        return jsonify({"ok": True, "result": result, "config": hub.get_public_config(), "state": hub.state})
    except AndroidTVError as exc:
        return jsonify({"ok": False, "error": exc.message}), 400


@app.route("/api/config/fan", methods=["POST"])
@require_auth
def api_config_fan():
    data = _json_dict()
    try:
        result = hub.configure_fan_driver(data)
        return jsonify({"ok": True, "result": result, "config": hub.get_public_config(), "state": hub.state})
    except (AtombergError, FanBridgeError, BroadlinkError, Exception) as exc:
        return jsonify({"ok": False, "error": getattr(exc, "message", str(exc))}), 400


@app.route("/api/config/light", methods=["POST"])
@require_auth
def api_config_light():
    data = _json_dict()
    try:
        result = hub.configure_light_driver(data)
        return jsonify({"ok": True, "result": result, "config": hub.get_public_config(), "state": hub.state})
    except (LightBridgeError, BroadlinkError, Exception) as exc:
        return jsonify({"ok": False, "error": getattr(exc, "message", str(exc))}), 400


@app.route("/api/test/device", methods=["POST"])
@require_auth
def api_test_device():
    data = _json_dict()
    device = str(data.get("device") or "").strip().lower()
    try:
        res = hub.test_device(device)
        return jsonify({"ok": True, **res, "state": hub.state, "config": hub.get_public_config()})
    except (AtombergError, FanBridgeError, LightBridgeError, PlugBridgeError, AndroidTVError, BroadlinkError, Exception) as exc:
        return jsonify({"ok": False, "error": getattr(exc, "message", str(exc))}), 400


@app.route("/api/ir/discover", methods=["GET"])
@require_auth
def api_ir_discover():
    try:
        devs = hub.ir_client.discover_devices()
        return jsonify({"ok": True, "devices": devs})
    except BroadlinkError as exc:
        return jsonify({"ok": False, "error": exc.message}), 400


@app.route("/api/config/broadlink", methods=["POST"])
@require_auth
def api_config_broadlink():
    data = _json_dict()
    host = str(data.get("host") or "")
    enabled = bool(data.get("enabled", True))
    res = hub.configure_broadlink(host=host, enabled=enabled)
    return jsonify({"ok": True, "result": res, "config": hub.get_public_config(), "state": hub.state})


@app.route("/api/ir/learn", methods=["POST"])
@require_auth
def api_ir_learn():
    data = _json_dict()
    slot = str(data.get("slot") or "").strip()
    host = str(data.get("host") or hub.config.get("broadlink", {}).get("host") or "").strip()
    if not slot:
        return jsonify({"ok": False, "error": "Missing IR slot name"}), 400
    try:
        saved = hub.ir_client.learn_code(slot_name=slot, host=host)
        return jsonify({"ok": True, "slot": saved, "slots": hub.ir_client.list_learned_keys()})
    except BroadlinkError as exc:
        return jsonify({"ok": False, "error": exc.message}), 400


@app.route("/api/config/preferences", methods=["POST"])
@require_auth
def api_config_preferences():
    data = _json_dict()
    cfg = hub.update_preferences(data)
    return jsonify({"ok": True, "config": cfg, "state": hub.state})


@app.route("/api/room/select", methods=["POST"])
@require_auth
def api_room_select():
    data = _json_dict()
    chosen = hub.set_active_room(str(data.get("room") or "bedroom"))
    reply_lang = str(data.get("reply_lang") or hub.config.get("reply_lang") or "auto")
    eff_lang = str(session.get("last_lang") or "english") if reply_lang == "auto" else reply_lang
    reply_text, tts_lang = build_reply(
        {"device": "room", "action": "select", "language": eff_lang, "params": {"room": chosen}, "room": chosen},
        hub.state,
    )
    return jsonify({
        "ok": True,
        "active_room": chosen,
        "reply": reply_text,
        "tts_lang": tts_lang,
        "state": hub.state,
        "delayed_tasks": hub.scheduler.list_delayed_tasks(),
    })


@app.route("/api/config/plug", methods=["POST"])
@require_auth
def api_config_plug():
    data = _json_dict()
    result = hub.configure_plug_driver(data)
    return jsonify({"ok": True, "result": result, "config": hub.get_public_config(), "state": hub.state})


@app.route("/api/tv/channels", methods=["GET", "POST"])
@require_auth
def api_tv_channels():
    if request.method == "GET":
        return jsonify({"ok": True, "tv_channels": hub.config.get("tv_channels", {})})
    data = _json_dict()
    ok, res = hub.save_tv_channel(
        name=str(data.get("name") or ""),
        channel_num=data.get("channel"),
    )
    if not ok:
        return jsonify({"ok": False, "error": res}), 400
    return jsonify({"ok": True, "tv_channels": res, "config": hub.get_public_config()})


@app.route("/api/tv/channels/<path:name>", methods=["DELETE"])
@require_auth
def api_delete_tv_channel(name: str):
    if not hub.delete_tv_channel(name):
        return jsonify({"ok": False, "error": "Channel not found"}), 404
    return jsonify({"ok": True, "tv_channels": hub.config.get("tv_channels", {}), "config": hub.get_public_config()})


@app.route("/api/config/ai", methods=["POST"])
@require_auth
def api_config_ai():
    data = _json_dict()
    result = hub.configure_ai(data)
    return jsonify({"ok": True, "result": result, "config": hub.get_public_config()})


@app.route("/api/scenes/custom", methods=["GET", "POST"])
@require_auth
def api_custom_scenes():
    if request.method == "GET":
        return jsonify({"ok": True, "custom_scenes": hub.config.get("custom_scenes", [])})
    data = _json_dict()
    ok, res = hub.save_custom_scene(
        name=str(data.get("name") or ""),
        steps=data.get("steps") or [],
        scene_id=str(data.get("id") or ""),
    )
    if not ok:
        return jsonify({"ok": False, "error": res}), 400
    return jsonify({"ok": True, "scene": res, "custom_scenes": hub.config.get("custom_scenes", [])})


@app.route("/api/scenes/custom/<scene_id>", methods=["DELETE"])
@require_auth
def api_delete_custom_scene(scene_id: str):
    if not hub.delete_custom_scene(scene_id):
        return jsonify({"ok": False, "error": "Scene not found"}), 404
    return jsonify({"ok": True, "custom_scenes": hub.config.get("custom_scenes", [])})


@app.route("/api/schedules", methods=["GET", "POST"])
@require_auth
def api_schedules():
    if request.method == "GET":
        return jsonify({"ok": True, "schedules": hub.config.get("schedules", [])})
    data = _json_dict()
    sched_params = data.get("params")
    if sched_params is not None and not isinstance(sched_params, dict):
        return jsonify({"ok": False, "error": "Invalid params (expected object)"}), 400
    ok, res = hub.add_schedule(
        time_hhmm=str(data.get("time") or ""),
        device=str(data.get("device") or "fan"),
        action=str(data.get("action") or "on"),
        params=sched_params or {},
        room=str(data.get("room") or hub.state.get("active_room") or "bedroom"),
        label=str(data.get("label") or ""),
    )
    if not ok:
        return jsonify({"ok": False, "error": res}), 400
    return jsonify({"ok": True, "schedule": res, "schedules": hub.config.get("schedules", [])})


@app.route("/api/schedules/<sched_id>", methods=["DELETE"])
@require_auth
def api_delete_schedule(sched_id: str):
    if not hub.delete_schedule(sched_id):
        return jsonify({"ok": False, "error": "Schedule not found"}), 404
    return jsonify({"ok": True, "schedules": hub.config.get("schedules", [])})


@app.route("/api/timers/delayed", methods=["GET", "POST"])
@require_auth
def api_delayed_timers():
    if request.method == "GET":
        return jsonify({"ok": True, "delayed_tasks": hub.scheduler.list_delayed_tasks()})
    data = _json_dict()
    del_params = data.get("params")
    if del_params is not None and not isinstance(del_params, dict):
        return jsonify({"ok": False, "error": "Invalid params (expected object)"}), 400
    try:
        secs = int(data.get("seconds", 60))
        if secs < 1 or secs > 86400:
            raise ValueError
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Invalid seconds (must be an integer between 1 and 86400)"}), 400
    task = hub.schedule_delayed_action(
        seconds=secs,
        device=str(data.get("device") or "plug"),
        action=str(data.get("action") or "off"),
        params=del_params or {},
        room=str(data.get("room") or hub.state.get("active_room") or "bedroom"),
        label=str(data.get("label") or ""),
    )
    return jsonify({"ok": True, "delayed_task": task, "delayed_tasks": hub.scheduler.list_delayed_tasks()})


@app.route("/api/timers/delayed/<task_id>", methods=["DELETE"])
@require_auth
def api_cancel_delayed_timer(task_id: str):
    hub.scheduler.cancel_delayed_task(task_id)
    return jsonify({"ok": True, "delayed_tasks": hub.scheduler.list_delayed_tasks()})


if __name__ == "__main__":
    hub.start_scheduler()
    host = os.environ.get("BILLA_HOST", "0.0.0.0")
    port = int(os.environ.get("BILLA_PORT", "5055"))
    use_ssl = os.environ.get("BILLA_SSL", "1") != "0"

    if use_ssl:
        cert_file, key_file, lan_ips = ensure_https_cert()
        print(f"Billa HTTPS Local  : https://127.0.0.1:{port}")
        for ip in lan_ips:
            print(f"Billa HTTPS Mobile : https://{ip}:{port}")
        app.run(host=host, port=port, debug=False, ssl_context=(cert_file, key_file))
    else:
        lan_ips = get_lan_ipv4_addresses()
        print(f"Billa HTTP Local   : http://127.0.0.1:{port}")
        for ip in lan_ips:
            print(f"Billa HTTP LAN     : http://{ip}:{port}")
        app.run(host=host, port=port, debug=False)
